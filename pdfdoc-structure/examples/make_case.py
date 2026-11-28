"""Generate the synthetic minimal input in an explicitly selected directory."""
import argparse
import json
from pathlib import Path
import pymupdf


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory", type=Path)
    dest = ap.parse_args().directory
    dest.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=540)
    page.insert_text((48, 54), "Sensor calibration", fontsize=18)
    page.insert_text((48, 102), "We report the measured response delay.", fontsize=11)
    page.insert_text((48, 150), "Table 1. Response delay", fontsize=11)
    for x in [48, 180, 300]:
        page.draw_line((x,172),(x,232))
    for y in [172,202,232]:
        page.draw_line((48,y),(300,y))
    for x,y,text in [(54,192,"Sensor"),(187,192,"Delay"),(54,222,"A"),(187,222,"17 ms")]:
        page.insert_text((x,y),text,fontsize=10)
    doc.save(dest/"sensor.pdf")
    doc.close()
    data={"case_id":"sensor-example","materials":["sensor.pdf"],
          "output_contract":{"case_id":"string","tables":"array","sources":"array","status":"string"}}
    (dest/"case.json").write_text(json.dumps(data,indent=2),encoding="utf-8")
    (dest/"task.md").write_text("Extract Table 1 with its page and cell geometry.\n", encoding="utf-8")


if __name__ == "__main__":
    main()

