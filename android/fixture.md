# Offline Media3 sync clip

The sample app and playback tests share `app/src/main/res/raw/sample_h264_aac.mp4`.
All shapes and audio are generated locally. The 20-second clip is 1280 × 720 at
30 fps with closed, one-second GOPs, B frames and stereo AAC-LC at 48 kHz.
The center timecode shows minutes, seconds and frame number. The dot flashes
at the top of the dial for the first three frames of each second, aligned
with a 100 ms, 880 Hz pulse. The moving arc shows the fraction of the second.
This provides a visual and audible sanity check for seek behavior and A/V sync.

To regenerate from the android directory, save the following as a temporary
Python script and run it with Python 3, Pillow, and FFmpeg with libx264.
The optional FONT environment variable can select another monospaced TTF.

```python
import math, os, subprocess
from PIL import Image, ImageDraw, ImageFont

font = os.getenv("FONT", "/System/Library/Fonts/Menlo.ttc")
small, large = [ImageFont.truetype(font, size) for size in (27, 78)]
target = "app/src/main/res/raw/sample_h264_aac.mp4"
audio = "aevalsrc=0.18*sin(2*PI*880*t)*lt(mod(t\\,1)\\,0.1):s=48000:d=20"
cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pixel_format", "rgb24",
       "-video_size", "1280x720", "-framerate", "30", "-i", "pipe:0",
       "-f", "lavfi", "-i", audio, "-c:v", "libx264", "-profile:v", "high",
       "-pix_fmt", "yuv420p", "-crf", "19", "-g", "30", "-sc_threshold", "0",
       "-bf", "2", "-x264-params", "b-adapt=0", "-c:a", "aac", "-profile:a", "aac_low",
       "-ac", "2", "-b:a", "128k", "-movflags", "+faststart", target]
with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
    for frame in range(600):
        second, tick = divmod(frame, 30)
        image = Image.new("RGB", (1280, 720), "#102c2b")
        draw = ImageDraw.Draw(image)
        mint, pulse = "#8ce4bd", "#ffd079" if tick < 3 else "#8ce4bd"
        draw.text((56, 55), "A/V SYNC", font=small, fill=mint, anchor="lm")
        draw.text((1224, 55), "720p / 30", font=small, fill=mint, anchor="rm")
        for i in range(30):
            angle = 2 * math.pi * i / 30
            x, y = math.sin(angle), -math.cos(angle)
            outer = 282 if i % 5 == 0 else 272
            draw.line((640 + x*260, 340 + y*260, 640 + x*outer, 340 + y*outer),
                      fill="#65978d", width=5)
        draw.ellipse((400, 100, 880, 580), outline="#234c48", width=7)
        draw.arc((400, 100, 880, 580), -90, -90 + tick*12, fill=mint, width=7)
        angle = 2 * math.pi * tick / 30
        x, y = 640 + 236*math.sin(angle), 340 - 236*math.cos(angle)
        r = 25 if tick < 3 else 14
        draw.ellipse((x-r, y-r, x+r, y+r), fill=pulse)
        draw.text((640, 338), f"00:{second:02d}:{tick:02d}", font=large, anchor="mm", fill="white")
        draw.text((640, 422), "PULSE" if tick < 3 else "880 Hz", font=small, anchor="mm", fill=pulse)
        for i in range(20):
            left = 50 + i*59
            draw.rectangle((left, 656, left+53, 667), fill=mint if i <= second else "#325956")
        proc.stdin.write(image.tobytes())
    proc.stdin.close()
    if proc.wait():
        raise SystemExit("FFmpeg encoding failed")
```
