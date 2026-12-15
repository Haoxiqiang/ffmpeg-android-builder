"""Guard against silently disabled decoders and unexpected playback capabilities."""
import os
from pathlib import Path
import sys

build, prefix = map(Path, sys.argv[1:])
enabled = {line.split()[1] for header in ("config.h", "config_components.h")
           for line in (build / header).read_text().splitlines()
           if line.startswith("#define CONFIG_") and line.endswith(" 1")}

# The VP9 split filter is an implicit dependency used by the player.
required = {"CONFIG_VP9_SUPERFRAME_SPLIT_BSF", "CONFIG_PCM_S16LE_DECODER", "CONFIG_ADPCM_IMA_WAV_DECODER"}
for flag in os.environ["FFMPEG_PROFILE_CONFIGURATION_FLAGS"].split():
    option, _, names = flag.partition("=")
    if option in ("--enable-decoder", "--enable-demuxer", "--enable-parser", "--enable-bsf"):
        kind = option.split("-")[-1].upper()
        required.update(f"CONFIG_{name.upper()}_{kind}" for name in names.split(",") if "*" not in name)
if not required <= enabled:
    raise SystemExit(f"Missing FFmpeg components: {sorted(required - enabled)}")
unwanted = {name for name in enabled if name.endswith(("_ENCODER", "_MUXER", "_PROTOCOL"))}
unwanted.update(enabled.intersection({"CONFIG_" + name for name in
                                     ("NETWORK", "FFMPEG", "FFPROBE", "FFPLAY", "GPL", "NONFREE")}))
if unwanted:
    raise SystemExit(f"Unexpected FFmpeg configuration: {sorted(unwanted)}")
for name in ("avformat", "avcodec", "avutil", "swscale", "swresample", "dav1d"):
    path = prefix / "lib" / f"lib{name}.a"
    if not path.is_file() or not path.stat().st_size:
        raise SystemExit(f"Missing or empty library: {path}")
