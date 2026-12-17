"""重現歷史資料：下載台中測站逐時污染物與氣象觀測到 data/raw/（已在 .gitignore）。

    python data/download.py                      # 西屯、忠明、大里
    python data/download.py --stations 豐原 沙鹿
"""
from airwise.tools.history import main

if __name__ == "__main__":
    main()
