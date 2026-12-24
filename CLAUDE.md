# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Flask app for a Raspberry Pi that records camera video while sampling a GPIO sync input once per frame. Each recording produces a pair of files in `config.DATA_FOLDER`:

- `<basename>_<YYYYmmdd-HHMMSS>.mjpeg`: the video
- `<same name>.mjpeg.npy`: an int8 array, one element per frame, holding the sync input state (0/1)

The point of the project is that array index N corresponds to video frame N. Preserve that when changing the recording path.

## Commands

```bash
pip install -r requirements.txt    # cv2 and libcamera are also imported but not listed here
python set_password.py             # set the web password, needed before the first run
python app.py                      # serves https://cclab-camera.local:5000, on all interfaces
python vidextract.py --file <path>.mjpeg   # prints .npy shape and video frame count, to check they match
```

`app.py` opens the GPIO chip and starts the camera at import time, so it can't be run or imported without the Pi hardware. `vidextract.py` needs only OpenCV and numpy. There are no tests, linter or build step.

## Architecture

`app.py` owns a single module-level `Picamera2` instance, `gpio` object and `CameraStatus`, shared by all request threads. The camera runs continuously in a video configuration with `main` and `lores` streams, and has two independent consumers:

- **Recording**: `/start` sets `camera.pre_callback = cb_frame` and attaches an `MJPEGEncoder` to `main`. For each frame, picamera2 calls `cb_frame` and then the encoder in one pass under `camera.lock`. `cb_frame` samples the GPIO input only if the encoder is in `camera.encoders`, so sampling starts on the first encoded frame. `/stop` removes the callback and the encoder together under `camera.lock`, so both end on the same frame, then stops the encoder and closes the writer. The page asks for confirmation and sends `/stop?filename=<recording>`; if that isn't the current recording, nothing is stopped. Messages about ignored starts and stops use Flask's `flash`. Don't replace this with `stop_encoder()`, which can leave extra samples, or `stop_recording()`, which would also stop the camera and the live preview.
- **Sync data**: `SyncDataWriter` (`sync_data_writer.py`) holds samples in memory, and a background thread adds them to the `.npy` every `config.SYNC_WRITE_INTERVAL` seconds, updating the length in the header in place. The file can be read with `np.load` during recording or after a crash. `append` never touches the disk, so it doesn't delay the camera callback. This module has no hardware imports.
- **Live preview**: `/video_feed` streams multipart JPEG through `Camera` (`camera_pi2.py`), a `BaseCamera` (`base_camera.py`) subclass. One background thread captures JPEGs and wakes every client through `CameraEvent`; it exits after 10 seconds with no clients and restarts on the next request. State is on the class, not the instance.

`/status` is a server-sent events stream that sends `camera_status.status()` as JSON once a second. `templates/index.html` uses it to fill in the Recording section and to show either the Start or the Stop form.

**Focus**: `POST /focus` (`{"position": <dioptres>}`) and `POST /focus/auto` move the Camera Module 3 lens. Autofocus scans once, then holds the result in manual mode. Both hold `recording_lock` and return 409 while recording. The position is saved to `config.FOCUS_FILE` (`focus.json`, not in git) and restored at startup. Don't use picamera2's `autofocus_cycle()`: it blocks the preview until the scan ends.

**Selected files**: `POST /files/download` (form field `name`, repeated) streams a zip through `zip_stream.py`, which has no hardware imports. `POST /files/delete` (`{"names": [...]}`) deletes permanently. Both take video names, include the matching `.npy`, and refuse the recording in progress. `find_recordings` accepts only names found in the data folder, so paths can't escape it. Delete removes the `.npy` first and the video last, so a failed delete stays in the list. It also checks `Origin`.

**Password**: `auth.py` (no hardware imports) checks every request in `before_request`, so new routes are protected automatically; only `/login` is open. There is one shared password. `set_password.py` saves its hash and the session key to `config.AUTH_FILE` (`~/.config/vidsyncapp/auth.json`), outside the repo. `app.py` exits at startup if that file is missing or invalid. Never put the password or this file in the repo.

**HTTPS**: `https_server.py` (no hardware imports) creates a self-signed certificate on first use in `config.CERT_FILE` and `config.KEY_FILE`, outside the repo. It names the host and not the IP address, which DHCP can change. Plain HTTP on the same port is redirected without reaching the app. Don't switch to Flask's `ssl_context` option: it does the handshake in the main thread, so one idle connection blocks everyone. Don't add HSTS, because browsers then refuse a self-signed certificate.

`config_vidsync.py` holds the hardware-specific settings: GPIO chip and line names, data folder, camera sizes and formats, overlay text style. `RPiVidSyncGPIO.py` wraps gpiod.

## Gotchas

- The frame number/time overlay is drawn on `lores` only. The recording uses `main`, and the preview's `capture_file` call doesn't select a stream (picamera2 defaults to `main`), so neither shows it.
- `config.CAMERA_BITRATE` is unused; the encoder bitrate is hardcoded in `/start`.
- `/files` renders `list.html`, which doesn't exist. The index page lists the downloads instead.
- `vidsync.py` is an earlier command-line version. It references `MyGPIO`, whose definition is commented out (it became `RPiVidSyncGPIO`), so it doesn't currently run.
- `vidextract.py --save` is accepted but does nothing; the image-writing code is commented out.
