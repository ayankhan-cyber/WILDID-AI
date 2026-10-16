import cv2
import time
from pathlib import Path

VIDEO_PATH = Path("data/videos/Waghdoh  video.mp4")


def main():
    if not VIDEO_PATH.exists():
        print(f"ERROR: Video not found: {VIDEO_PATH}")
        return

    cap = cv2.VideoCapture(str(VIDEO_PATH))

    if not cap.isOpened():
        print("ERROR: OpenCV could not open the video.")
        return

    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    print("Video opened successfully!")
    print(f"Resolution: {width} x {height}")
    print(f"Video FPS: {fps:.2f}")
    print(f"Total frames: {total_frames}")

    start = time.perf_counter()
    frames_read = 0

    while frames_read < total_frames:
        ok, frame = cap.read()

        if not ok:
            break

        frames_read += 1

    elapsed = time.perf_counter() - start
    cap.release()

    print(f"Frames successfully read: {frames_read}")
    print(f"Reading time: {elapsed:.2f} seconds")

    if elapsed > 0:
        print(f"Video-reading speed: {frames_read / elapsed:.2f} FPS")


if __name__ == "__main__":
    main()