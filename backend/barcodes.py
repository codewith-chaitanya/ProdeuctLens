"""Scan clear, approximately horizontal or vertical EAN-8, EAN-13 and UPC-A labels."""

from itertools import groupby

LEFT = "0001101 0011001 0010011 0111101 0100011 0110001 0101111 0111011 0110111 0001011".split()
RIGHT = ["".join("1" if c == "0" else "0" for c in word) for word in LEFT]
EVEN = [word[::-1] for word in RIGHT]
PARITY = "LLLLLL LLGLGG LLGGLG LLGGGL LGLLGG LGGLLG LGGGLL LGLGLG LGLGGL LGGLGL".split()


def decode(bits):
    half = (len(bits) - 11) // 2
    if not (bits.startswith("101") and bits.endswith("101") and bits[3+half:8+half] == "01010"):
        return ""
    parity = result = ""
    try:
        for start in range(3, 3 + half, 7):
            item = bits[start:start+7]
            parity += "L" if item in LEFT else "G"
            result += str((LEFT if item in LEFT else EVEN).index(item))
        if half == 42:
            result = str(PARITY.index(parity)) + result
        elif "G" in parity:
            return ""
        for start in range(8 + half, len(bits) - 3, 7):
            result += str(RIGHT.index(bits[start:start+7]))
        return result
    except ValueError:
        return ""


def scan(line):
    low, high = min(line), max(line)
    if high - low < 50:
        return
    runs = [(dark, len(list(group))) for dark, group in groupby(line, lambda c: c < (low + high) / 2)]
    offset = 0
    for i, (dark, width) in enumerate(runs):
        start = offset
        offset += width
        if not dark or i == 0 or runs[i-1][1] < 4 * width:
            continue
        for count, modules in ((59, 95), (43, 67)):
            if i + count >= len(runs) or runs[i+count][1] < width * 4:
                continue
            step = sum(w for _, w in runs[i:i+count]) / modules
            if step < 1 or not 0.5 <= width / step <= 1.6:
                continue
            bits = "".join("1" if line[start + int((j + 0.5) * step)] < (low + high) / 2 else "0"
                           for j in range(modules))
            for row in (bits, bits[::-1]):
                if value := decode(row):
                    yield value


def read_codes(img):
    gray = img.convert("L")
    for axis in (0, 1):
        size = gray.size[axis]
        cross = gray.size[1-axis]
        for n in range(1, 24):
            pos = n * cross // 24
            box = (0, pos, size, pos+1) if axis == 0 else (pos, 0, pos+1, size)
            yield from scan(gray.crop(box).tobytes())
