"""Creates synthetic test clips (different colours/patterns, sizes and lengths) with ffmpeg."""
import subprocess
from pathlib import Path


def make_clips(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    specs = {
        "saigon_city_traffic.mp4": ("testsrc2=s=1920x1080:r=30", 6),        # landscape, long
        "datanla_waterfall.mp4": ("cellauto=s=720x1280:r=30:rule=110", 4),  # vertical
        "tea_hills_sunrise.mov": ("life=s=640x360:r=25:ratio=0.3", 4),      # small
        "hotel_room.mp4": ("smptebars=s=1280x720:r=30", 1.2),               # shorter than a scene
    }
    for name, (src, dur) in specs.items():
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", src, "-t", str(dur),
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(folder / name)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "gradients=s=1200x800:d=1",
                    "-frames:v", "1", str(folder / "price_bus_breakfast.jpg")], check=True)
    return folder


def make_audio(path: Path, seconds: float, freq: int) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=f={freq}:d={seconds}",
                    "-ac", "2", str(path)], check=True)
    return path


if __name__ == "__main__":
    print(make_clips(Path("examples/clips")))
