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
