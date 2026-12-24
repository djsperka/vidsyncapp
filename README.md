# Video Sync App

Records video from a Raspberry Pi camera and samples a sync input once per frame. You control it from a web page.

## Opening the page

Go to **https://cclab-camera.local:5000** and sign in with the password from whoever runs the Pi. The `.local` name normally works only from the same local network as the Pi.

### Your browser will show a security warning

This is expected. The first time you connect, the browser asks you to confirm. After that, it may keep showing "Not Secure" in the address bar.

Browsers trust a site when a recognized organization has vouched for its certificate. The Pi made its own certificate, so no one has vouched for it. **Your connection is still encrypted.** What the browser can't confirm is that you're connected to the Pi and not to something pretending to be it.

You can check that yourself, before you continue past the warning and enter the password:

1. Ask whoever runs the Pi for the certificate's SHA-256 fingerprint. Get it in person or by another route you trust, not from the page itself.
2. In Firefox, choose **Advanced**, then **View Certificate**, and find **SHA-256** under Fingerprints. Other browsers show it in their certificate details.
3. If the two match, go back and accept the warning. **If they don't match, don't continue or enter the password.** Tell whoever runs the Pi.

You should see the warning once per browser for each address you use. If it comes back at the same address, check the fingerprint again. The certificate may have been replaced, so ask before you accept it.

## Using the app

The page has three sections: **Preview** (live video and focus), **Recording** (start and stop) and **Files** (finished recordings). Everyone signed in sees and controls the same camera, so check that nobody else is using it before you change anything.

### 1. Set up

1. Point the camera at your subject, using the live video in **Preview** to frame it.
2. Connect your sync signal to the Pi, or ask whoever runs the Pi to do it. The page doesn't show the sync signal, so make a short test recording to check it (see [What's in the files](#whats-in-the-files)).
3. Focus the camera.

### 2. Focus

- **Autofocus** focuses once on the center of the image, then holds that position. It takes about a second.
- The **Focus** slider adjusts it by hand, from Far to Near. The video changes as you drag. The distance shown is approximate.

A good approach is to click **Autofocus**, then fine-tune with the slider. If autofocus can't find a sharp position, the lens goes back to where it was.

Focus before you measure any positions in the image, because changing the focus slightly changes the field of view. The setting is kept when the app restarts. You can't change the focus while recording.

### 3. Start recording

1. Under **Recording**, type a name. Use letters, numbers, dashes and underscores, and don't use slashes. The date and time are added for you, so you can use the same name again.
2. Click **Start Recording**.

The section now shows "Recording" in red, with the file name, elapsed time and number of frames. Check that the frame count is going up.

Only one recording can run at a time. If someone else is already recording, yours isn't started and a message tells you so.

**Closing the page or signing out doesn't stop the recording.** You can come back later, or stop it from another computer.

There is no time limit, but a recording uses roughly 1 GB per hour. Before a long one, ask whoever runs the Pi whether there is enough free space.

### 4. Stop recording

Click **Stop Recording**, check the file name and elapsed time, then confirm. Anyone signed in can stop any recording, so make sure it's yours. The new recording appears at the top of **Files**. If someone else stopped it, reload the page to see it.

### 5. Download

To download recordings with their sync data:

1. Under **Files**, tick the recordings you want. The box at the top of the list selects all of them, including any you have to scroll to see.
2. Click **Download selected**. You get one zip file with a video file and an npy file for each recording.

To get a single file, click **video** or **npy** in its row. The video may open in the browser instead of downloading. If so, right-click the link and choose to save it.

### 6. Delete

**Deleting is permanent. Download anything you want to keep first, and check that the files open.**

1. Tick the recordings to delete.
2. Click **Delete selected…**.
3. Check the list of names, then click the red button (such as **Delete 2 recordings**), or **Cancel** to keep them.

This deletes both the video and its npy file. A recording in progress can't be downloaded or deleted.

When you're finished, click **Sign out** at the top of the page.

### What's in the files

| File | Contents |
|---|---|
| `name_20261223-141014.mjpeg` | The video, at about 30 frames per second. The name includes the date and time recording started. |
| `name_20261223-141014.mjpeg.npy` | The state of the sync input for each video frame: 1 for on, 0 for off |

The first value belongs to the first video frame, the second value to the second frame, and so on. Keep the two files together. To read the sync data in Python:

```python
import numpy as np

sync = np.load("name_20261223-141014.mjpeg.npy")
print(len(sync))                                # number of frames
print(np.flatnonzero(np.diff(sync)) + 1)        # frames where the signal changed, counting from 0
```

If no frames are listed for a test recording, the signal didn't change or isn't reaching the Pi.

The sync input is read once per frame, so a pulse shorter than about 33 ms can be missed. The video file doesn't store its frame rate, so some players may show it at the wrong speed. Use frame numbers for timing, not the player's clock.

## Running the app on the Pi

```bash
pip install -r requirements.txt
python set_password.py      # first time, or to change the password
python app.py
```

`app.py` prints the certificate's fingerprint when it starts. To see it at any other time:

```bash
openssl x509 -in ~/.config/vidsyncapp/cert.pem -noout -fingerprint -sha256
```

### Removing the warning

The warning goes away with a certificate from a recognized authority. That needs a DNS name for the Pi, such as one from campus IT, because these certificates aren't issued for `.local` names. Replace `cert.pem` and `key.pem` in `~/.config/vidsyncapp/` with the new files, restart the app, and open the page using the DNS name.
