#!/usr/bin/env python
import os
import json
import math
import re
import time
from datetime import datetime
import glob
import threading
from urllib.parse import urlsplit
from flask import Flask, render_template, Response, request, jsonify, send_from_directory, redirect, url_for, flash

# local hardware-specific definitions here
import config_vidsync as config

# camera
from picamera2 import MappedArray, Picamera2
from picamera2.encoders import H264Encoder, MJPEGEncoder
from picamera2.outputs import FileOutput
from libcamera import Transform, controls

# opencv
import cv2

# local camera wrapper
from camera_pi2 import Camera

# local gpio wrapper
from RPiVidSyncGPIO import RPiVidSyncGPIO   

# writes sync data to disk during recording
from sync_data_writer import SyncDataWriter

# sends several files as one zip
from zip_stream import zip_stream

# password protection
from auth import init_auth

# encrypted connections
from https_server import ensure_certificate, run_https

# camera status class
# Source - https://stackoverflow.com/a/47955313
# Posted by Martijn Pieters, modified by community. See post 'Timeline' for change history
# Retrieved 2026-04-14, License - CC BY-SA 4.0

from dataclasses import dataclass

@dataclass(unsafe_hash=True)
class CameraStatus:
    '''Class for keeping track of camera status.'''
    is_recording: bool = False
    recording_start_time: float = 0.0
    recording_frame_count: int = 0
    recording_filename: str = ''
    data_filename: str = ''
    writer: SyncDataWriter = None
    encoder: MJPEGEncoder = None
    focus_position: float = 1.0     # dioptres (1 / distance in meters), 0 is far away

    def status(self) -> dict:
        if not self.is_recording:
            return {"is_recording": False, "focus": self.focus_position}
        return {
            "is_recording": True,
            "focus": self.focus_position,
            "filename": self.recording_filename,
            "elapsed": time.time() - self.recording_start_time,
            "frames": self.recording_frame_count,
        }



# These exit if there is no password or usable certificate, before using the hardware
app = Flask(__name__)
init_auth(app, config.AUTH_FILE)
tls_context = ensure_certificate(config.CERT_FILE, config.KEY_FILE)

gpio = RPiVidSyncGPIO(chip_id=config.CHIP_ID, led_line_id=config.LED_LINE_ID, input_line_id=config.INPUT_LINE_ID)

camera = Picamera2()
camera.video_configuration.main.size = config.CAMERA_MAIN_SIZE
camera.video_configuration.main.format = config.CAMERA_MAIN_FORMAT
camera.video_configuration.enable_lores()
camera.video_configuration.lores.size = config.CAMERA_LORES_SIZE
camera.video_configuration.lores.format = config.CAMERA_LORES_FORMAT
camera.controls.FrameRate = config.CAMERA_FRAMERATE
camera.video_configuration.transform = Transform(vflip=1)  # 
camera.configure("video")

camera.start()
camera_status = CameraStatus()
recording_lock = threading.Lock()      # held while starting or stopping a recording, or changing focus


def set_focus(position):
    """Move the lens to a fixed position and hold it there."""
    position = min(max(float(position), 0.0), config.FOCUS_MAX)
    camera.set_controls({"AfMode": controls.AfModeEnum.Manual, "LensPosition": position})
    camera_status.focus_position = position

def save_focus():
    # Write a new file and rename it, so that the old one is never left half written
    tmp = config.FOCUS_FILE + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump({"position": camera_status.focus_position}, f)
        os.replace(tmp, config.FOCUS_FILE)
    except OSError as e:
        print("Could not save focus to {:s}: {}".format(config.FOCUS_FILE, e))

def parse_focus(data):
    """Get the position from {"position": number}. Raises ValueError if it isn't valid."""
    position = data.get("position") if isinstance(data, dict) else None
    if isinstance(position, bool) or not isinstance(position, (int, float)):
        raise ValueError("position must be a number")
    try:
        position = float(position)
    except OverflowError:
        raise ValueError("position is too large")
    if not math.isfinite(position):
        raise ValueError("position must be finite")
    return position

def load_focus():
    try:
        with open(config.FOCUS_FILE) as f:
            return parse_focus(json.load(f))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        print("Could not read focus from {:s}, using the default: {}".format(config.FOCUS_FILE, e))
    return CameraStatus.focus_position

def autofocus(timeout=5.0):
    """Focus once. Returns the lens position, or None if it didn't focus."""
    # Not camera.autofocus_cycle(), because that blocks the preview until it finishes
    camera.set_controls({"AfMode": controls.AfModeEnum.Auto, "AfTrigger": controls.AfTriggerEnum.Start})
    scanning = False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        metadata = camera.capture_metadata()
        state = metadata.get("AfState")
        if state == controls.AfStateEnum.Scanning:
            scanning = True
        elif scanning and state == controls.AfStateEnum.Focused:
            return metadata["LensPosition"]
        elif scanning and state == controls.AfStateEnum.Failed:
            return None
    return None

set_focus(load_focus())



def get_created_time(path):
    """Get the time a video was created, as text."""
    # /start puts it in the filename. The file's own modified time is when recording ended,
    # so only use that for files that were named some other way.
    created = datetime.fromtimestamp(os.stat(path).st_mtime)
    match = re.search(r"_(\d{8}-\d{6})\.mjpeg$", path)
    if match:
        try:
            created = datetime.strptime(match.group(1), "%Y%m%d-%H%M%S")
        except ValueError:
            pass
    return created.strftime("%Y-%m-%d %H:%M:%S")

def render_index():
    #filenames=[os.path.basename(f) for f in glob.glob(os.path.join(config.DATA_FOLDER, '*.mjpeg'))]
    filenames=[(os.path.basename(f),os.stat(f).st_size,get_created_time(f)) for f in glob.glob(os.path.join(config.DATA_FOLDER, '*.mjpeg'))]
    filenames.sort(key=lambda f: f[2], reverse=True)    # newest first
    return render_template('index.html', is_recording=camera_status.is_recording, files=filenames,
                           recording_filename=camera_status.recording_filename,
                           focus=camera_status.focus_position, focus_max=config.FOCUS_MAX,
                           files_visible=config.FILES_VISIBLE)

@app.route('/', methods=['GET', 'POST'])
def index():
    return render_index()

def cb_frame(request):
    
    # Picamera2 calls this and then the encoder for each frame, in one pass under camera.lock.
    # Only sample frames that the encoder will get, so that sample N belongs to video frame N.
    is_encoding = camera_status.encoder in camera.encoders

    # check status of input bit, save it
    if is_encoding:
        camera_status.writer.append(gpio.get_input())

    # txt on preview
    txt = "{:05d} : {:s}".format(camera_status.recording_frame_count, time.strftime("%Y-%m-%d %X"))
    with MappedArray(request, "lores") as m:
        cv2.putText(m.array, txt, config.OV_TEXT_ORIGIN, config.OV_TEXT_FONT, config.OV_TEXT_SCALE, config.OV_TEXT_COLOR, config.OV_TEXT_THICKNESS)
    if is_encoding:
        camera_status.recording_frame_count += 1

# /start and /stop redirect to the index page, so that reloading the page can't repeat them
@app.route('/stop', methods=['GET'])
def stop_recording():
    print("Stop recording requested")
    with recording_lock:
        # The page sends the recording that the user confirmed. It may have ended since,
        # and someone else may have started another one.
        filename = request.args.get('filename')
        if not camera_status.is_recording or filename not in (None, camera_status.recording_filename):
            if filename:
                flash(f"{filename} had already been stopped, so nothing was changed.")
            return redirect(url_for('index'))

        # Stop sampling and encoding between frames, so both end on the same frame.
        # camera.stop_encoder() can't do this. The camera keeps running for the live preview.
        with camera.lock:
            camera.pre_callback = None
            camera.encoders.discard(camera_status.encoder)
        camera_status.is_recording = False

        try:
            camera_status.encoder.stop()    # writes any frames it still holds
        finally:
            camera_status.writer.close()
        print("Saved {:d} frames of data to {:s}".format(camera_status.recording_frame_count, os.path.join(config.DATA_FOLDER, camera_status.data_filename)))
    return redirect(url_for('index'))

@app.route('/start', methods=['GET'])
def start_recording():

    basename = request.args.get('basename', default=None, type=str)
    print("Start recording requested {:s}".format(basename))

    with recording_lock:
        if camera_status.is_recording:
            flash(f"Your recording was not started, because {camera_status.recording_filename} is already being recorded.")
            return redirect(url_for('index'))

        # generate filename based on timestamp
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        filename = f"{basename}_{timestamp}.mjpeg"
        data_filename = filename + ".npy"

        # Pre-pend data folder to filename
        encoder = MJPEGEncoder(1000000)
        encoder.output = FileOutput(os.path.join(config.DATA_FOLDER, filename))
        writer = SyncDataWriter(os.path.join(config.DATA_FOLDER, data_filename), config.SYNC_WRITE_INTERVAL)

        # cb_frame uses these, so set them before it can be called
        camera_status.recording_start_time = time.time()
        camera_status.recording_frame_count = 0
        camera_status.recording_filename = filename
        camera_status.data_filename = data_filename
        camera_status.writer = writer
        camera_status.encoder = encoder

        # cb_frame does not sample until start_encoder has added the encoder
        camera.pre_callback = cb_frame
        try:
            camera.start_encoder(encoder, name="main")
        except Exception:
            camera.pre_callback = None
            writer.close()
            raise
        camera_status.is_recording = True

    return redirect(url_for('index'))

@app.route('/focus', methods=['POST'])
def focus():
    try:
        position = parse_focus(request.get_json(silent=True))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    with recording_lock:
        if camera_status.is_recording:
            return jsonify(error="Focus is locked while recording"), 409
        set_focus(position)
        save_focus()
        return jsonify(focus=camera_status.focus_position)

@app.route('/focus/auto', methods=['POST'])
def focus_auto():
    with recording_lock:
        if camera_status.is_recording:
            return jsonify(error="Focus is locked while recording"), 409
        position = None
        try:
            position = autofocus()
        finally:
            # hold the new position, or go back to the previous one
            set_focus(camera_status.focus_position if position is None else position)
        if position is not None:
            save_focus()
        return jsonify(focus=camera_status.focus_position, focused=position is not None)

def gen(camera):
    """Video streaming generator function."""
    yield b'--frame\r\n'
    while True:
        frame = camera.get_frame()
        yield b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n--frame\r\n'


@app.route('/video_feed')
def video_feed():
    """Video streaming route. Put this in the src attribute of an img tag."""
    return Response(gen(Camera(camera)),
                    mimetype='multipart/x-mixed-replace; boundary=frame')


def get_camera_status():
    while True:
        #yield f"data: The time is {time.strftime('%X')}\n\n"
        yield f"data: {json.dumps(camera_status.status())}\n\n"
        time.sleep(1)

@app.route('/status')
def status():
    return Response(get_camera_status(), mimetype='text/event-stream')

# @app.route("/files")
# def list_files():
#     """Endpoint to list files on the server."""
#     files = []
#     for filename in os.listdir(config.DATA_FOLDER):
#         path = os.path.join(config.DATA_FOLDER, filename)
#         if os.path.isfile(path):
#             files.append(filename)
#     return jsonify(files)

@app.route('/files')
def list_files():
     filenames=os.listdir(config.DATA_FOLDER)
     return render_template('list.html', files=filenames )

def find_recordings(names):
    """Check selected video names. Returns (paths, error response), one of which is None.

    Call with recording_lock held.
    """
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        return None, (jsonify(error="No recordings selected"), 400)
    # Only accept names that are in the data folder, which also rules out paths like ../
    videos = {os.path.basename(f): f for f in glob.glob(os.path.join(config.DATA_FOLDER, '*.mjpeg'))}
    names = list(dict.fromkeys(names))
    unknown = [n for n in names if n not in videos]
    if unknown:
        return None, (jsonify(error="Not found: " + ", ".join(unknown) + ". Reload the page and try again."), 404)
    if camera_status.is_recording and camera_status.recording_filename in names:
        return None, (jsonify(error=camera_status.recording_filename + " is still being recorded"), 409)
    return [videos[n] for n in names], None

@app.route('/files/download', methods=['POST'])
def download_selected():
    """Send the selected videos and their npy files as one zip."""
    files = []
    def close_files():
        for _, f in files:
            f.close()

    # Open everything first, so that a problem is reported instead of sending a broken zip,
    # and deleting a file during the download doesn't affect it.
    with recording_lock:
        paths, error = find_recordings(request.form.getlist('name'))
        if error:
            return error
        try:
            for path in paths:
                files.append((os.path.basename(path), open(path, 'rb')))
                try:
                    files.append((os.path.basename(path) + '.npy', open(path + '.npy', 'rb')))
                except FileNotFoundError:
                    pass    # send the video alone
        except OSError as e:
            close_files()
            return jsonify(error=f"Could not read the files: {e.strerror}"), 500

    response = Response(zip_stream(files), mimetype='application/zip')
    response.call_on_close(close_files)
    zip_name = time.strftime("vidsync_%Y%m%d-%H%M%S.zip")
    response.headers['Content-Disposition'] = f'attachment; filename="{zip_name}"'
    return response

@app.route('/files/delete', methods=['POST'])
def delete_selected():
    """Permanently delete the selected videos and their npy files."""
    # Make sure this came from our own page and not another website
    origin = request.headers.get('Origin')
    if origin is not None and urlsplit(origin).netloc != request.host:
        return jsonify(error="Files can only be deleted from the Video Sync page"), 403

    data = request.get_json(silent=True)
    deleted = []
    failed = []
    with recording_lock:
        paths, error = find_recordings(data.get('names') if isinstance(data, dict) else None)
        if error:
            return error
        for path in paths:
            name = os.path.basename(path)
            try:
                # Video last. If it can't be deleted, it stays in the list and can be tried again.
                try:
                    os.remove(path + '.npy')
                except FileNotFoundError:
                    pass
                os.remove(path)
                deleted.append(name)
            except OSError as e:
                failed.append({"name": name, "error": e.strerror})
    print("Deleted {}, failed {}".format(deleted, failed))
    return jsonify(deleted=deleted, failed=failed)

@app.route('/files/<path:filename>')
def download(filename):
    return send_from_directory(os.path.abspath(config.DATA_FOLDER), filename, as_attachment=False)
#here for attachment i went with flase otherwise it gonna download all the contents of the files



if __name__ == '__main__':
    run_https(app, '0.0.0.0', 5000, tls_context)

