"""perfmanager 아이콘을 만든다. 직접 그린 단순한 막대그래프 그림이며 외부 그림을 쓰지 않는다.

사용: .venv\\Scripts\\python build\\make_icon.py  -> build\\files\\perfmanager.ico (16, 32, 48, 256 픽셀)
exe, 설치 파일, 트레이 아이콘이 이 파일을 함께 쓴다.
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "files" / "perfmanager.ico"
SIZE = 256
BACKGROUND = (31, 78, 121, 255)
BAR_COLOR = (120, 200, 255, 255)
BAR_HEIGHTS = (0.42, 0.68, 0.55)


def draw() -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw_ = ImageDraw.Draw(image)
    radius = 40
    draw_.rounded_rectangle((0, 0, SIZE - 1, SIZE - 1), radius=radius, fill=BACKGROUND)
    base = SIZE - 52
    bar_width = 44
    gap = 22
    left = (SIZE - (3 * bar_width + 2 * gap)) // 2
    for index, fraction in enumerate(BAR_HEIGHTS):
        x0 = left + index * (bar_width + gap)
        top = base - int((SIZE - 120) * fraction)
        draw_.rounded_rectangle((x0, top, x0 + bar_width, base), radius=10, fill=BAR_COLOR)
    draw_.line((left - 10, base, left + 3 * bar_width + 2 * gap + 10, base), fill=(255, 255, 255, 255), width=8)
    return image


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    image = draw()
    image.save(OUT, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    print(f"아이콘을 만들었습니다: {OUT}")


if __name__ == "__main__":
    main()
