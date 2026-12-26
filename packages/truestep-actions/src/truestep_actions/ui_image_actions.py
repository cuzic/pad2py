"""UI要素セレクタではなく画面上の画像一致で判定する`UIAutomation.IfImage`系アクションのロジック層。

design/dsl_format_findings.md 知見58・206で実機確認済みの`UIAutomation.IfImage.ExistsOnScreen`
(`FindAllImages: False`・単一画像・`SearchAlgorithm: Legacy`の組み合わせ)のみ対応する。
PAD自身の画像照合アルゴリズム(Tolerance値の正確な意味論・Legacy/Advancedアルゴリズムの
違い)はブラックボックスのため、ここでの実装は**正確な再現ではなく近似**であることを
明記する(知見184・197のCSV変換近似と同じ、「でっち上げるよりはっきり近似と明記する」方針)。
"""
from __future__ import annotations

from pathlib import Path

from .errors import PadActionError


class ImageMatchingUnavailableError(PadActionError):
    pass


def _contains_exact_image(screen, image, *, mode: str = "RGB") -> bool:
    width, height = image.size
    if width > screen.width or height > screen.height:
        return False

    pixels = screen.convert(mode).tobytes()
    target = image.convert(mode).tobytes()
    channels = len(mode)
    stride = screen.width * channels
    row_size = width * channels
    rows = [target[i:i + row_size] for i in range(0, len(target), row_size)]
    # A row with fewer repetitions of its first pixel is less likely to match
    # a large uniform area and force a full candidate comparison.
    anchor = min(range(height), key=lambda y: rows[y].count(rows[y][:channels]))
    anchor_row = rows[anchor]
    remaining_rows = [((y - anchor) * stride, row) for y, row in enumerate(rows) if y != anchor]
    for y in range(screen.height - height + 1):
        row_start = (y + anchor) * stride
        row_end = row_start + stride
        offset = pixels.find(anchor_row, row_start, row_end)
        while offset != -1:
            if (offset - row_start) % channels == 0 and all(
                pixels.startswith(row, offset + delta) for delta, row in remaining_rows
            ):
                return True
            offset = pixels.find(anchor_row, offset + 1, row_end)
    return False


def _contains_solid_color(screen, size, color, distance: int) -> bool:
    from PIL import Image, ImageChops

    channels = screen.convert("RGB").split()
    mask = Image.new("L", screen.size, 255)
    for channel, value in zip(channels, color):
        allowed = channel.point([255 if abs(pixel - value) <= distance else 0 for pixel in range(256)])
        mask = ImageChops.darker(mask, allowed)
    return _contains_exact_image(mask, Image.new("L", size, 255), mode="L")


def image_exists_on_screen(
    image_path: str, tolerance: int = 10, *, script_file: str | None = None,
) -> bool:
    """画面全体から`image_path`のPNG画像を探し、見つかれば`True`を返す。

    `script_file` が指定された場合、相対パスはそのスクリプトのディレクトリを基準にする。

    複数色の画像を正の許容差で探すときは `pyautogui.locate()` に委譲する。
    PADのTolerance(知見206のダイアログ説明文
    「basicアルゴリズムの推奨値は10、advancedは4」より、0以上の整数で小さいほど厳密と
    推測される)を、pyautoguiの`confidence`(0.0-1.0、大きいほど厳密)へ
    `confidence = 1 - tolerance / 100`という単純な線形近似で変換する。**この変換式は
    PAD自身の画像照合アルゴリズムとの厳密な対応が実機確認されていない近似**であり、
    Tolerance値を変えたときの実際の一致/不一致の閾値がPAD実機と完全に一致する保証は無い
    (design/dsl_format_findings.md 知見206参照)。`pyautogui`は生成スクリプトの実行環境に
    別途インストールが必要(`truestep_actions`自体の依存関係には含まれない——知見38以来の
    方針通り、生成先のpywinauto/pyautoguiスクリプトが使うランタイム依存)。
    許容差が0以下の場合は RGB ピクセルを直接照合する。単色画像では各 RGB チャンネルの
    差を許容差に比例した範囲で比較する。画面キャプチャには Pillow、正の許容差での
    非単色画像の照合には OpenCV が必要。
    """
    try:
        import pyautogui
    except ImportError as exc:
        raise ImageMatchingUnavailableError(
            "Install PyAutoGUI and Pillow to capture the screen for "
            "UIAutomation.IfImage.ExistsOnScreen. Approximate matching of "
            "multicolor images also requires opencv-python."
        ) from exc

    if script_file is not None:
        image_path = str(Path(script_file).resolve().parent / image_path)
    from PIL import Image

    with Image.open(image_path) as image:
        rgb = image.convert("RGB")
    screen = pyautogui.screenshot()
    if rgb.width > screen.width or rgb.height > screen.height:
        return False
    if tolerance <= 0:
        return _contains_exact_image(screen, rgb)
    if all(low == high for low, high in rgb.getextrema()):
        distance = 255 * min(100, tolerance) // 100
        return _contains_solid_color(screen, rgb.size, rgb.getpixel((0, 0)), distance)

    confidence = 1 - min(100, tolerance) / 100
    # Avoid normalized correlation on a grayscale template with zero variance.
    darkest, lightest = rgb.convert("L").getextrema()
    options = {"grayscale": False} if darkest == lightest else {}
    try:
        location = pyautogui.locate(rgb, screen, confidence=confidence, **options)
    except getattr(pyautogui, "ImageNotFoundException", ()):
        return False
    return location is not None
