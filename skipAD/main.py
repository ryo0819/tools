import os
import sys
import time

import pyautogui as pag

ad_png_path = "ad1.png"
# 画像を探す間隔（秒）。待たずに探し続けると CPU を使い切ってしまう
interval = 1


def screen_scale():
    # スクショの座標とクリック座標の比率（Retina の mac では 2、通常のディスプレイでは 1）
    return pag.screenshot().size[0] / pag.size()[0]


def find_and_click(image_path, scale):
    # 画像が見つかればその中心をクリックして True、見つからなければ False を返す
    try:
        icon_loc = pag.locateOnScreen(image_path, confidence=0.8)
    except pag.ImageNotFoundException:
        return False
    if icon_loc is None:
        return False
    # 広告位置にカーソル移動&スキップ
    x, y = pag.center(icon_loc)
    pag.click(x / scale, y / scale)
    return True


def main():
    if not os.path.isfile(ad_png_path):
        sys.exit(f"{ad_png_path} が見つかりません。README の手順2を行ってください。")

    scale = screen_scale()

    # 同時押しのhotkeyメソッドでは、ウィンドウの切り替えができなかったので人間の動きを再現
    pag.keyDown("command")
    pag.press("tab")
    pag.keyUp("command")

    try:
        while True:
            find_and_click(ad_png_path, scale)
            time.sleep(interval)
    except KeyboardInterrupt:
        sys.exit("強制終了しました。(正常)")


if __name__ == "__main__":
    main()
