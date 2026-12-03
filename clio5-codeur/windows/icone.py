"""Genere clio5.ico (prise OBD + eclair, comme l'appli Android)."""
import sys
from PIL import Image, ImageDraw

S = 256
im = Image.new('RGBA', (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle((8, 8, S - 8, S - 8), 48, fill=(26, 30, 36, 255))
d.polygon([(40, 80), (216, 80), (196, 190), (60, 190)], fill=(255, 193, 7, 255))   # prise OBD
for i in range(8):
    x = 62 + i * 18
    d.rectangle((x, 100, x + 8, 120), fill=(26, 30, 36, 255))
    d.rectangle((x + 4, 145, x + 12, 165), fill=(26, 30, 36, 255))
d.polygon([(140, 20), (100, 128), (130, 128), (112, 236), (168, 110), (136, 110), (160, 20)],
          fill=(229, 57, 53, 255), outline=(255, 255, 255, 255))                    # eclair
im.save(sys.argv[1] if len(sys.argv) > 1 else 'clio5.ico', sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
