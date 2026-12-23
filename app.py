#!/usr/bin/env python
import os
import json
import time
import glob
import threading
from flask import Flask, render_template, Response, request, jsonify, send_from_directory, redirect, url_for
import flask_cors

# local hardware-specific definitions here
import config_vidsync as config

# camera
from picamera2 import MappedArray, Picamera2
from picamera2.encoders import H264Encoder, MJPEGEncoder
from picamera2.outputs import FileOutput
from libcamera import Transform

# opencv
import cv2

# local camera wrapper
from camera_pi2 import Camera

# local gpio wrapper
from RPiVidSyncGPIO import RPiVidSyncGPIO   

# writes sync data to disk during recording
from sync_data_writer import SyncDataWriter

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

    def status(self) -> dict:
        if not self.is_recording:
            return {"is_recording": False}
        return {
            "is_recording": True,
            "filename": self.recording_filename,
            "elapsed": time.time() - self.recording_start_time,
            "frames": self.recording_frame_count,
        }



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
recording_lock = threading.Lock()      # held while starting or stopping a recording



app = Flask(__name__)
flask_cors.CORS(app)


def render_index():
    #filenames=[os.path.basename(f) for f in glob.glob(os.path.join(config.DATA_FOLDER, '*.mjpeg'))]
    filenames=[(os.path.basename(f),os.stat(f).st_size) for f in glob.glob(os.path.join(config.DATA_FOLDER, '*.mjpeg'))]
    return render_template('index.html', is_recording=camera_status.is_recording, files=filenames)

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
        if not camera_status.is_recording:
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

@app.route('/files/<path:filename>')
def download(filename):
    return send_from_directory(os.path.abspath(config.DATA_FOLDER), filename, as_attachment=False)
#here for attachment i went with flase otherwise it gonna download all the contents of the files



if __name__ == '__main__':
    app.run(host='0.0.0.0', threaded=True)

