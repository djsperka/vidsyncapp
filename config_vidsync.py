'''
Config.py
Configuration vars for rpi cam sync project
'''
import os
from cv2 import FONT_HERSHEY_SIMPLEX

# device name for the chip
CHIP_ID = "/dev/gpiochip15"

# line for LED
LED_LINE_ID = "GPIO16"

# input signal line
INPUT_LINE_ID = "GPIO23"

# folder for video/data files
DATA_FOLDER = "/home/cclab/work/data"

# seconds between writes of sync data to disk while recording
SYNC_WRITE_INTERVAL = 5.0

# number of files visible at a time on the web page, the rest are reached by scrolling
FILES_VISIBLE = 8

# hashed password for the web page, written by set_password.py. Keep it outside the repo.
AUTH_FILE = os.path.expanduser("~/.config/vidsyncapp/auth.json")

# HTTPS certificate and key, created on first use. To use another certificate, replace both files.
CERT_FILE = os.path.expanduser("~/.config/vidsyncapp/cert.pem")
KEY_FILE = os.path.expanduser("~/.config/vidsyncapp/key.pem")

# overlay text
OV_TEXT_COLOR = (0, 255, 0)
OV_TEXT_ORIGIN = (0, 30)
OV_TEXT_FONT = FONT_HERSHEY_SIMPLEX
OV_TEXT_SCALE = 1
OV_TEXT_THICKNESS = 2

# camera settings
CAMERA_FRAMERATE = 30.0
CAMERA_BITRATE = 1000000
CAMERA_MAIN_SIZE = (800, 600)
CAMERA_MAIN_FORMAT = 'RGB888'
CAMERA_LORES_SIZE = (640, 320)
CAMERA_LORES_FORMAT = 'YUV420'

# focus, in dioptres (1 / distance in meters). 15 is about 7 cm.
FOCUS_MAX = 15.0

# the last focus position is saved here and restored at startup
FOCUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "focus.json")
