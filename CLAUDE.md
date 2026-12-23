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
python app.py                      # serves on 0.0.0.0:5000
python vidextract.py --file <path>.mjpeg   # prints .npy shape and video frame count, to check they match
```

`app.py` opens the GPIO chip and starts the camera at import time, so it can't be run or imported without the Pi hardware. `vidextract.py` needs only OpenCV and numpy. There are no tests, linter or build step.

## Architecture

`app.py` owns a single module-level `Picamera2` instance, `gpio` object and `CameraStatus`, shared by all request threads. The camera runs continuously in a video configuration with `main` and `lores` streams, and has two independent consumers:

- **Recording**: `/start` sets `camera.pre_callback = cb_frame` and attaches an `MJPEGEncoder` to `main`. `cb_frame` runs for each frame: it stores the GPIO input at `data[recording_frame_count]`, then increments the count. `/stop` removes the callback, stops the encoder and saves the array. It uses `start_encoder`/`stop_encoder` deliberately, because `stop_recording()` would stop the camera and with it the live preview.
- **Live preview**: `/video_feed` streams multipart JPEG through `Camera` (`camera_pi2.py`), a `BaseCamera` (`base_camera.py`) subclass. One background thread captures JPEGs and wakes every client through `CameraEvent`; it exits after 10 seconds with no clients and restarts on the next request. State is on the class, not the instance.

`/status` is a server-sent events stream of `camera_status.status()`, which `templates/index.html` inserts as HTML.

`config_vidsync.py` holds the hardware-specific settings: GPIO chip and line names, data folder, camera sizes and formats, overlay text style. `RPiVidSyncGPIO.py` wraps gpiod.

## Gotchas

- The sync data buffer is fixed at 21600 entries. The code comment says 2 hours at 30fps, but that is 12 minutes; past it, `cb_frame` indexes out of bounds.
- The frame number/time overlay is drawn on `lores` only. The recording uses `main`, and the preview's `capture_file` call doesn't select a stream (picamera2 defaults to `main`), so neither shows it.
- `config.CAMERA_BITRATE` is unused; the encoder bitrate is hardcoded in `/start`.
- `/files` renders `list.html`, which doesn't exist. The index page lists the downloads instead.
- `index.html` hardcodes `http://localhost:5000/status`, so status updates only work in a browser on the Pi itself.
- `vidsync.py` is an earlier command-line version. It references `MyGPIO`, whose definition is commented out (it became `RPiVidSyncGPIO`), so it doesn't currently run.
- `vidextract.py --save` is accepted but does nothing; the image-writing code is commented out.
