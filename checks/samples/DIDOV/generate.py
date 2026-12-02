"""Generate reproducible, fictional display metrology fixtures. Run with bundled Python."""

import csv
from pathlib import Path
from openpyxl import Workbook


def generate(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "paired.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Panel ID", "Lot ID", "구분", "위치", "CD (nm)"])
        for i, delta in enumerate([-20, -18, -22, -16, -24, -20], 1):
            for group, center in [("정상", 100), ("불량", 100 + delta)]:
                for pos, offset in [("왼쪽", -1), ("오른쪽", 1)]:
                    value = center + offset
                    w.writerow(
                        [
                            f"{i:03}",
                            f"L{(i-1)//3+1}",
                            group,
                            pos,
                            f"{value/1000:.3f} µm" if pos == "왼쪽" else value,
                        ]
                    )
    with (folder / "process.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["순서", "Panel ID", "CD (nm)"])
        for i in range(30):
            w.writerow([i + 1, f"P{i+1:03}", [99, 101, 100, 100.5, 99.5][i % 5]])
    book = Workbook()
    book.remove(book.active)
    for name, off in [("Lot A", 0), ("Lot B", 3)]:
        ws = book.create_sheet(name)
        ws.append(["측정 원본 예제"])
        ws.append(["Panel ID", "CD", None])
        ws.merge_cells("B2:C2")
        ws.append([None, "왼쪽", "오른쪽"])
        ws.append([None, "nm", "nm"])
        for i in range(1, 4):
            ws.append([off + i, 98 + i, 102 + i])
            ws.cell(ws.max_row, 1).number_format = "000"
        ws.append(["평균", 100, 104])
    ws = book.create_sheet("설비 목록")
    ws.append(["설비", "담당"])
    ws.append(["EQ1", "A"])
    book.save(folder / "multi_header.xlsx")


if __name__ == "__main__":
    generate(Path(__file__).resolve().parent)
