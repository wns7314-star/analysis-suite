"""Run · TAT 현황: 분석 워크스페이스와 별개로 켜는 프로그램 (RunTAT.exe)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "modules" / "runtat"))
from app import launch

if __name__ == "__main__":
    launch()
