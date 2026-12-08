"""Makes the fictional EDS report table used by the capture checks: a real PDF (vector text, like a
report exported by the EDS software) and a screen capture of it as a PDF viewer shows it (100 %).
Values are invented.  Run: python make_pdf_capture.py  (needs matplotlib and pdftoppm)."""
import subprocess
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

HEAD = ['Element', 'At. No.', 'Netto', 'Mass\n[%]', 'Mass Norm.\n[%]', 'Atom\n[%]', 'abs. error [%]\n(1 sigma)',
        'rel. error [%]\n(1 sigma)']
ROWS = [['Si', '14', '1845', '40', '42.5', '30', '0.31', '0.4'],
        ['O', '8', '2210', '35', '37.2', '45.5', '0.42', '1.2'],
        ['C', '6', '512', '19.1', '20.3', '24.5', '0.25', '1.3']]
WIDTHS = [0.9, 0.75, 0.75, 0.75, 1.05, 0.75, 1.2, 1.2]


def main(folder=Path(__file__).parent):
    fig = plt.figure(figsize=(sum(WIDTHS) + 0.6, 2.3))
    ax = fig.add_axes([0, 0, 1, 1]); ax.axis('off')
    W, H = sum(WIDTHS) + 0.6, 2.3
    ax.set_xlim(0, W); ax.set_ylim(0, H)
    ax.text(0.3, 2.05, 'Spectrum: Point 1', fontsize=10, family='DejaVu Sans', va='center')
    top, head_h, row_h = 1.8, 0.45, 0.32
    x = 0.3
    for w, h in zip(WIDTHS, HEAD):
        ax.text(x + 0.06, top - head_h / 2, h, fontsize=8.5, family='DejaVu Sans', va='center', ha='left', fontweight='bold')
        x += w
    ax.plot([0.3, W - 0.3], [top, top], color='#666', lw=0.8)
    ax.plot([0.3, W - 0.3], [top - head_h, top - head_h], color='#666', lw=0.8)
    y = top - head_h
    for r in ROWS:
        x = 0.3
        for k, (w, v) in enumerate(zip(WIDTHS, r)):
            if k == 0:
                ax.text(x + 0.06, y - row_h / 2, v, fontsize=8.5, family='DejaVu Sans', va='center', ha='left')
            else:
                ax.text(x + w - 0.08, y - row_h / 2, v, fontsize=8.5, family='DejaVu Sans', va='center', ha='right')
            x += w
        y -= row_h
        ax.plot([0.3, W - 0.3], [y, y], color='#bbb', lw=0.5)
    pdf = folder / 'eds_report_table.pdf'
    fig.savefig(pdf)
    subprocess.run(['pdftoppm', '-r', '110', '-png', '-singlefile', str(pdf), str(folder / 'eds_report_pdf_capture')], check=True)


if __name__ == '__main__':
    main()
