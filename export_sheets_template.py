from datetime import date
from pathlib import Path
import openpyxl

from config import load_settings
from importer import parse_excel_base
from storage import (
    CORRIDAS_HEADERS,
    DEFAULT_FORMAS_PG,
    FORMAS_PG_HEADERS,
    MOTOBOYS_HEADERS,
    new_id,
)


def build_google_sheets_workbook(output_path: Path, include_excel_data: bool = True) -> dict:
    wb = openpyxl.Workbook()

    # 1. Aba Corridas
    ws_c = wb.active
    ws_c.title = "Corridas"
    ws_c.append(CORRIDAS_HEADERS)

    motoboys_set: set[str] = set()
    methods_set: set[str] = set()
    imported_count = 0

    if include_excel_data:
        settings = load_settings()
        excel_path = Path(settings.get("excel_source_path", ""))
        if excel_path.exists():
            parsed = parse_excel_base(excel_path)
            for r in parsed["rides"]:
                ws_c.append([r.get(h, "") for h in CORRIDAS_HEADERS])
            motoboys_set = parsed["motoboys"]
            methods_set = parsed["methods"]
            imported_count = len(parsed["rides"])

    # 2. Aba Motoboys
    ws_m = wb.create_sheet("Motoboys")
    ws_m.append(MOTOBOYS_HEADERS)
    today = date.today().isoformat()
    for mb in sorted(motoboys_set):
        if mb:
            ws_m.append([new_id("mb-"), mb, "", 75.0, "Sim", today])

    # 3. Aba FormasPagamento
    ws_f = wb.create_sheet("FormasPagamento")
    ws_f.append(FORMAS_PG_HEADERS)
    known_fp = set()
    for fp in DEFAULT_FORMAS_PG:
        ws_f.append([fp[h] for h in FORMAS_PG_HEADERS])
        known_fp.add(fp["nome"])
    for m in sorted(methods_set):
        if m and m not in known_fp:
            gera = "Sim" if m == "FIADO" else "Não"
            ws_f.append([new_id("fp-"), m, gera, "Sim", "Não"])

    wb.save(output_path)
    return {
        "output": str(output_path),
        "corridas": imported_count,
        "motoboys": len(motoboys_set),
    }


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "Potencia_Express_Google_Sheets.xlsx"
    res = build_google_sheets_workbook(out, include_excel_data=True)
    print("Planilha gerada:", res)
