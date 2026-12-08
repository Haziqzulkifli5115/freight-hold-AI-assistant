import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fha import config, ocr, privacy

n = int(sys.argv[1]) if len(sys.argv) > 1 else 4
out = config.VAR_DIR / "redacted"
out.mkdir(exist_ok=True)
ev = sqlite3.connect(config.EVIDENCE_DB)
rows = ev.execute("""SELECT file, page_from FROM documents WHERE doc_type='ID_CARD'
                     UNION ALL SELECT file, page_from FROM documents WHERE text LIKE '%call%' AND method='ocr'""").fetchall()
for file, page in rows[:n]:
    img = ocr._render(config.DOCS_DIR / file, page - 1, dpi=150)
    red = privacy.redact_image(img)
    p = out / f"{Path(file).stem}_p{page}_redacted.png"
    red.save(p)
    print("wrote", p)
