from datetime import date, datetime
from pathlib import Path
import openpyxl

from storage import compute_splits, new_id


PAYMENT_ALIASES = {
    "FIDO": "FIADO",
    "FIAD": "FIADO",
    "FIADO": "FIADO",
    "DINHERO": "DINHEIRO",
    "DINHEIRO": "DINHEIRO",
    "PIX": "PIX",
    "PIX POTENCIA": "PIX POTÊNCIA",
    "PIX POTÊNCIA": "PIX POTÊNCIA",
    "PG": "PAGO",
    "PAGO": "PAGO",
}


def normalize_payment(raw: str | None) -> str:
    val = (raw or "").strip().upper()
    if not val:
        return "NÃO INFORMADO"
    return PAYMENT_ALIASES.get(val, val)


def parse_excel_base(excel_path: str | Path, limit: int | None = None) -> dict:
    """Lê e higieniza os registros da aba 'Base' da planilha Excel."""
    path = Path(excel_path)
    if not path.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {path}")

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    if "Base" not in wb.sheetnames:
        raise ValueError("Aba 'Base' não encontrada na planilha.")

    ws = wb["Base"]
    rides: list[dict] = []
    motoboys: set[str] = set()
    methods: set[str] = set()
    skipped = 0
    pending_count = 0

    for idx, row in enumerate(ws.iter_rows(values_only=True)):
        if idx == 0:
            continue  # Header row

        raw_date = row[0] if len(row) > 0 else None
        raw_origem = row[1] if len(row) > 1 else None
        raw_destino = row[2] if len(row) > 2 else None
        raw_valor = row[3] if len(row) > 3 else None
        raw_fp = row[6] if len(row) > 6 else None
        raw_motoboy = row[7] if len(row) > 7 else None
        raw_cliente = row[12] if len(row) > 12 else None

        # Ignora linhas vazias / fórmulas de preenchimento (Ano 1900)
        if not isinstance(raw_date, (datetime, date)):
            skipped += 1
            continue
        if raw_date.year < 2000:
            skipped += 1
            continue

        origem = str(raw_origem or "").strip().upper()
        destino = str(raw_destino or "").strip().upper()
        motoboy = str(raw_motoboy or "").strip().upper()
        destinatario = str(raw_cliente or "").strip().upper()
        if destinatario == "*":
            destinatario = ""
        # Na aba Base, a Origem representa o cliente solicitante/pagador
        cliente = origem

        try:
            valor = float(raw_valor) if raw_valor is not None else 0.0
        except (TypeError, ValueError):
            valor = 0.0

        if not origem and not destino and valor <= 0:
            skipped += 1
            continue

        forma_pg = normalize_payment(str(raw_fp or ""))
        status = "Pendente" if forma_pg == "FIADO" else "Pago"
        if status == "Pendente":
            pending_count += 1

        data_iso = raw_date.strftime("%Y-%m-%d")
        v_moto, v_emp = compute_splits(valor, 75.0)

        rides.append(
            {
                "id": new_id("imp-"),
                "data": data_iso,
                "origem": origem,
                "destino": destino,
                "valor": round(valor, 2),
                "valor_motoboy": v_moto,
                "valor_empresa": v_emp,
                "forma_pagamento": forma_pg,
                "motoboy": motoboy,
                "cliente": cliente,
                "status": status,
                "data_baixa": "" if status == "Pendente" else data_iso,
                "observacao": "Importado da aba Base",
                "repasse_status": "Pendente",
                "data_repasse": "",
                "forma_baixa": "",
                "destinatario": destinatario,
            }
        )

        if motoboy:
            motoboys.add(motoboy)
        if forma_pg and forma_pg != "NÃO INFORMADO":
            methods.add(forma_pg)

        if limit and len(rides) >= limit:
            break

    wb.close()
    return {
        "rides": rides,
        "motoboys": motoboys,
        "methods": methods,
        "skipped": skipped,
        "pending_count": pending_count,
    }
