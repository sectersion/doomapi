import time
import uuid
import os
import subprocess
import tempfile
import shutil
import signal
from pathlib import Path

WAD_PATHS = {"doom1": "./doom/freedoom1.wad", "doom2": "./doom/freedoom2.wad"}

INSTANCE_TIMEOUT = 3600  # 1 hour


class DoomInstance:
    def __init__(self, instance_id, api_key, display_num, tmp_dir, xvfb_proc, doom_proc, ffmpeg_video_proc, ffmpeg_audio_proc):
        self.instance_id = instance_id
        self.api_key = api_key
        self.display_num = display_num
        self.tmp_dir = tmp_dir
        self.xvfb_proc = xvfb_proc
        self.doom_proc = doom_proc
        self.ffmpeg_video_proc = ffmpeg_video_proc
        self.ffmpeg_audio_proc = ffmpeg_audio_proc
        self.created_at = time.time()
        self.last_active = time.time()

    @property
    def display(self):
        return f":{self.display_num}"

    @property
    def frame_path(self):
        return self.tmp_dir / "frame.jpg"

    @property
    def audio_dir(self):
        return self.tmp_dir / "audio_segments"


class InstanceManager:
    def __init__(self):
        self._instances = {}
        self._used_displays = set()

    def free_display(self):
        for n in range(10, 200):
            if n not in self._used_displays:
                return n
        raise RuntimeError("No free displays available")

    def create_instance(self, api_key, wad):
        if wad not in WAD_PATHS:
            raise ValueError(f"Unknown WAD '{wad}'. Valid options: {list(WAD_PATHS.keys())}")

        display_num = self.free_display()
        self._used_displays.add(display_num)
        instance_id = uuid.uuid4().hex[:7]
        tmp_dir = Path(tempfile.mkdtemp(prefix=f"doom_{instance_id}_"))
        tmp_dir.joinpath("audio_segments").mkdir()

        xvfb_proc, doom_proc, ffmpeg_video_proc, ffmpeg_audio_proc = self.spawn(display_num, wad, tmp_dir)

        inst = DoomInstance(
            instance_id, api_key, display_num, tmp_dir,
            xvfb_proc, doom_proc, ffmpeg_video_proc, ffmpeg_audio_proc
        )
        self._instances[instance_id] = inst
        return inst

    def spawn(self, display_num, wad, tmp_dir):
        display = f":{display_num}"
        env = {**os.environ, "DISPLAY": display}
        wad_path = WAD_PATHS[wad]
        frame_path = tmp_dir / "frame.jpg"
        audio_dir = tmp_dir / "audio_segments"

        # 1. Xvfb
        xvfb_proc = subprocess.Popen(
            ["Xvfb", display, "-screen", "0", "640x480x24", "-ac"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        time.sleep(0.8)

        # 2. PrBoom+
        doom_proc = subprocess.Popen(
            ["prboom-plus", "-iwad", wad_path, "-width", "640", "-height", "480", "-nomusic"],
            env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        time.sleep(2.0)

        # 3. ffmpeg video — continuously overwrites frame.jpg
        ffmpeg_video_proc = subprocess.Popen(
            [
                "ffmpeg", "-loglevel", "quiet",
                "-f", "x11grab", "-framerate", "10",
                "-video_size", "640x480", "-i", display,
                "-vf", "fps=10", "-update", "1", "-q:v", "4",
                "-y", str(frame_path),
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

        # 4. ffmpeg audio — rolling 5s segments, keep 7 = 35s
        ffmpeg_audio_proc = subprocess.Popen(
            [
                "ffmpeg", "-loglevel", "quiet",
                "-f", "pulse", "-i", "default",
                "-c:a", "libvorbis", "-ar", "22050", "-ac", "1", "-b:a", "64k",
                "-f", "segment", "-segment_time", "5", "-segment_wrap", "7",
                "-strftime", "0",
                str(audio_dir / "seg%03d.ogg"),
            ],
            env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

        return xvfb_proc, doom_proc, ffmpeg_video_proc, ffmpeg_audio_proc

    def get_instance(self, instance_id, api_key):
        inst = self._instances.get(instance_id)
        if not inst:
            raise LookupError("Instance not found")
        if inst.api_key != api_key:
            raise PermissionError("Instance belongs to a different API key")
        inst.last_active = time.time()
        return inst

    def send_key(self, inst, key, action):
        from key_map import KEY_MAP
        keysym = KEY_MAP[key]
        xdotool_action = {"press": "key", "hold": "keydown", "release": "keyup"}[action]
        subprocess.run(
            ["xdotool", xdotool_action, "--clearmodifiers", f"--display={inst.display}", keysym],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def get_frame(self, inst):
        if not inst.frame_path.exists():
            raise FileNotFoundError("Frame not ready yet — instance may still be booting")
        return inst.frame_path.read_bytes()

    def get_audio(self, inst):
        segs = sorted(inst.audio_dir.glob("seg*.ogg"), key=lambda p: p.stat().st_mtime)
        segs = segs[-6:]  # last 30 seconds
        if not segs:
            raise FileNotFoundError("No audio captured yet")

        concat_file = inst.tmp_dir / "concat.txt"
        concat_file.write_text("\n".join(f"file '{s.resolve()}'" for s in segs))
        out = inst.tmp_dir / "audio_out.ogg"

        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "quiet",
             "-f", "concat", "-safe", "0",
             "-i", str(concat_file), "-c", "copy", str(out)],
        )
        return out.read_bytes()

    def destroy_instance(self, instance_id, api_key):
        inst = self._instances.pop(instance_id, None)
        if not inst:
            return
        if inst.api_key != api_key:
            self._instances[instance_id] = inst
            raise PermissionError("Not your instance")
        self._used_displays.discard(inst.display_num)
        for proc in [inst.ffmpeg_audio_proc, inst.ffmpeg_video_proc, inst.doom_proc, inst.xvfb_proc]:
            if proc and proc.poll() is None:
                try:
                    proc.send_signal(signal.SIGTERM)
                except Exception:
                    pass
        shutil.rmtree(inst.tmp_dir, ignore_errors=True)

    def reap_idle(self):
        while True:
            time.sleep(60)
            now = time.time()
            stale = [
                (iid, inst.api_key)
                for iid, inst in list(self._instances.items())
                if now - inst.last_active > INSTANCE_TIMEOUT
            ]
            for iid, key in stale:
                try:
                    self.destroy_instance(iid, key)
                except Exception:
                    pass