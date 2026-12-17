import json
import os
import socket
import threading
import webbrowser
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from config import APP_VERSION, BASE_DIR, BUNDLE_DIR, load_settings, save_settings
from importer import parse_excel_base
from storage import GoogleSheetsRepository, SQLiteRepository, resolve_debtor_name
from updater import check_for_update, download_and_apply_update

app = Flask(
    __name__,
    template_folder=str(BUNDLE_DIR / "templates"),
    static_folder=str(BUNDLE_DIR / "static"),
)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

_sqlite_repo = SQLiteRepository()
_sheets_repo: GoogleSheetsRepository | None = None


def get_repo():
    global _sheets_repo
    settings = load_settings()
    if settings.get("storage_mode") == "sheets":
        cred_path = Path(settings.get("credentials_file") or (BASE_DIR / "credentials.json"))
        sheet_id = (settings.get("spreadsheet_id") or "").strip()
        if cred_path.exists() and sheet_id:
            if (
                _sheets_repo is None
                or _sheets_repo.credentials_file != str(cred_path)
                or _sheets_repo.spreadsheet_id != sheet_id
            ):
                _sheets_repo = GoogleSheetsRepository(str(cred_path), sheet_id)
            return _sheets_repo, "sheets"
    return _sqlite_repo, "local"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/status", methods=["GET"])
def api_status():
    settings = load_settings()
    cred_path = Path(settings.get("credentials_file") or (BASE_DIR / "credentials.json"))
    repo, active_mode = get_repo()
    return jsonify(
        {
            "app_version": APP_VERSION,
            "storage_mode": active_mode,
            "configured_mode": settings.get("storage_mode", "local"),
            "spreadsheet_id": settings.get("spreadsheet_id", ""),
            "credentials_exists": cred_path.exists(),
            "excel_source_path": settings.get("excel_source_path", ""),
            "excel_exists": Path(settings.get("excel_source_path", "")).exists(),
        }
    )


@app.route("/api/atualizacoes/verificar", methods=["GET"])
def api_check_updates():
    return jsonify(check_for_update())


@app.route("/api/atualizacoes/aplicar", methods=["POST"])
def api_apply_update():
    data = request.get_json(force=True) or {}
    try:
        res = download_and_apply_update(data.get("download_url", ""))
        return jsonify(res)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/settings", methods=["POST"])
def api_settings():
    global _sheets_repo
    data = request.get_json(force=True) or {}
    updates = {}
    if "storage_mode" in data:
        updates["storage_mode"] = data["storage_mode"]
    if "spreadsheet_id" in data:
        updates["spreadsheet_id"] = (data["spreadsheet_id"] or "").strip()
    if "excel_source_path" in data:
        updates["excel_source_path"] = (data["excel_source_path"] or "").strip()

    if data.get("credentials_json"):
        raw_cred = data["credentials_json"].strip()
        try:
            parsed = json.loads(raw_cred)
        except json.JSONDecodeError as exc:
            return jsonify({"error": f"JSON de credenciais inválido: {exc}"}), 400
        cred_file = BASE_DIR / "credentials.json"
        cred_file.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
        updates["credentials_file"] = str(cred_file)

    _sheets_repo = None
    saved = save_settings(updates)
    return jsonify({"ok": True, "settings": saved})


@app.route("/api/sheets/init", methods=["POST"])
def api_sheets_init():
    global _sheets_repo
    settings = load_settings()
    cred_path = Path(settings.get("credentials_file") or (BASE_DIR / "credentials.json"))
    sheet_id = (settings.get("spreadsheet_id") or "").strip()
    if not cred_path.exists():
        return jsonify({"error": "Arquivo credentials.json não encontrado."}), 400
    if not sheet_id:
        return jsonify({"error": "Informe o ID da planilha do Google Sheets."}), 400

    try:
        repo = GoogleSheetsRepository(str(cred_path), sheet_id)
        info = repo.ensure_structure()
        _sheets_repo = repo
        save_settings({"storage_mode": "sheets"})
        return jsonify({"ok": True, "info": info})
    except Exception as exc:
        return jsonify({"error": f"Falha ao conectar no Google Sheets: {exc}"}), 500


@app.route("/api/sheets/sync", methods=["POST"])
def api_sheets_sync():
    repo, mode = get_repo()
    if mode == "sheets" and hasattr(repo, "invalidate_cache"):
        repo.invalidate_cache()
    return jsonify({"ok": True, "mode": mode})


@app.route("/api/import-base", methods=["POST"])
def api_import_base():
    data = request.get_json(silent=True) or {}
    settings = load_settings()
    excel_path = data.get("excel_path") or settings.get("excel_source_path")
    replace_existing = bool(data.get("replace_existing", False))
    limit = data.get("limit")
    limit = int(limit) if limit else None

    try:
        parsed = parse_excel_base(excel_path, limit=limit)
        repo, mode = get_repo()
        repo.ensure_motoboys_and_methods(parsed["motoboys"], parsed["methods"])
        count = repo.bulk_insert_rides(parsed["rides"], replace_existing=replace_existing)
        return jsonify(
            {
                "ok": True,
                "mode": mode,
                "imported": count,
                "skipped": parsed["skipped"],
                "pending_count": parsed["pending_count"],
                "motoboys_count": len(parsed["motoboys"]),
                "methods_count": len(parsed["methods"]),
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/corridas", methods=["GET"])
def api_list_corridas():
    repo, _ = get_repo()
    filters = {
        "data_inicio": request.args.get("data_inicio", "").strip(),
        "data_fim": request.args.get("data_fim", "").strip(),
        "status": request.args.get("status", "Todos").strip(),
        "motoboy": request.args.get("motoboy", "").strip(),
        "cliente": request.args.get("cliente", "").strip(),
        "forma_pagamento": request.args.get("forma_pagamento", "").strip(),
        "busca": request.args.get("busca", "").strip(),
    }
    page = max(1, int(request.args.get("page", 1)))
    per_page = min(200, max(10, int(request.args.get("per_page", 50))))

    all_rides = repo.list_rides(filters)
    total_count = len(all_rides)
    total_valor = round(sum(r["valor"] for r in all_rides), 2)
    total_motoboy = round(sum(r["valor_motoboy"] for r in all_rides), 2)
    total_empresa = round(sum(r["valor_empresa"] for r in all_rides), 2)
    pending_rides = [r for r in all_rides if r["status"] == "Pendente"]
    total_pendente = round(sum(r["valor"] for r in pending_rides), 2)

    start = (page - 1) * per_page
    end = start + per_page
    items = all_rides[start:end]

    return jsonify(
        {
            "items": items,
            "page": page,
            "per_page": per_page,
            "total": total_count,
            "total_pages": max(1, (total_count + per_page - 1) // per_page),
            "summary": {
                "total_corridas": total_count,
                "total_valor": total_valor,
                "total_motoboy": total_motoboy,
                "total_empresa": total_empresa,
                "total_pendente": total_pendente,
                "qtd_pendente": len(pending_rides),
            },
        }
    )


@app.route("/api/corridas", methods=["POST"])
def api_create_corrida():
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    if not data.get("origem") or not data.get("destino"):
        return jsonify({"error": "Origem e Destino são obrigatórios."}), 400

    # Se status não foi explicitamente enviado, verifica se a forma de pagamento gera pendência
    if not data.get("status"):
        fp_name = (data.get("forma_pagamento") or "").strip().upper()
        methods = repo.list_payment_methods()
        gera_pendencia = any(
            str(m.get("nome", "")).upper() == fp_name and str(m.get("gera_pendencia", "Não")) == "Sim"
            for m in methods
        )
        data["status"] = "Pendente" if gera_pendencia else "Pago"

    item = repo.create_ride(data)
    return jsonify(item), 201


@app.route("/api/corridas/<ride_id>", methods=["PUT"])
def api_update_corrida(ride_id: str):
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    try:
        item = repo.update_ride(ride_id, data)
        return jsonify(item)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404


@app.route("/api/corridas/<ride_id>", methods=["DELETE"])
def api_delete_corrida(ride_id: str):
    repo, _ = get_repo()
    repo.delete_ride(ride_id)
    return jsonify({"ok": True})


@app.route("/api/corridas/baixa", methods=["POST"])
def api_settle_corridas():
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    ride_ids = data.get("ride_ids") or []
    forma_baixa = data.get("forma_baixa") or data.get("forma_pagamento")
    data_baixa = data.get("data_baixa") or date.today().isoformat()
    count = repo.settle_rides(ride_ids, forma_pagamento=forma_baixa, data_baixa=data_baixa)
    return jsonify({"ok": True, "settled": count})


@app.route("/api/corridas/massa", methods=["POST"])
def api_bulk_corridas():
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    ride_ids = data.get("ride_ids") or []
    action = data.get("action") or "update"
    if action == "delete":
        count = repo.bulk_delete_rides(ride_ids)
        return jsonify({"ok": True, "affected": count})
    updates = data.get("updates") or {}
    count = repo.bulk_update_rides(ride_ids, updates)
    return jsonify({"ok": True, "affected": count})


@app.route("/api/nomenclatura", methods=["GET"])
def api_list_nomenclatura():
    repo, _ = get_repo()
    campo = (request.args.get("campo") or "cliente").strip()
    busca = (request.args.get("busca") or "").strip().lower()
    try:
        items = repo.list_distinct_field_values(campo)
        if busca:
            items = [i for i in items if busca in i["valor"].lower()]
        return jsonify({"items": items})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/nomenclatura/renomear", methods=["POST"])
def api_rename_nomenclatura():
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    campo = (data.get("campo") or "").strip()
    old_values = data.get("valores_antigos") or []
    new_value = data.get("novo_valor") or ""
    try:
        count = repo.rename_field_values(campo, old_values, new_value)
        return jsonify({"ok": True, "updated": count})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/devedores", methods=["GET"])
def api_devedores():
    repo, _ = get_repo()
    busca = (request.args.get("busca") or "").strip().lower()
    pending = repo.list_rides({"status": "Pendente"})

    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in pending:
        debtor = resolve_debtor_name(r)
        if busca and busca not in debtor.lower():
            continue
        grouped[debtor].append(r)

    today = date.today()
    debtors = []
    for debtor, rides in grouped.items():
        dates = [r["data"] for r in rides if r.get("data")]
        oldest = min(dates) if dates else ""
        days_late = 0
        if oldest:
            try:
                days_late = max(0, (today - datetime.strptime(oldest, "%Y-%m-%d").date()).days)
            except ValueError:
                days_late = 0

        debtors.append(
            {
                "devedor": debtor,
                "qtd_pendentes": len(rides),
                "valor_total": round(sum(r["valor"] for r in rides), 2),
                "data_mais_antiga": oldest,
                "dias_atraso": days_late,
                "ride_ids": [r["id"] for r in rides],
                "corridas": rides[:50],  # preview das 50 mais recentes
            }
        )

    debtors.sort(key=lambda d: d["valor_total"], reverse=True)
    total_geral = round(sum(d["valor_total"] for d in debtors), 2)
    return jsonify({"items": debtors, "total_geral": total_geral, "total_devedores": len(debtors)})


@app.route("/api/relatorio-cliente", methods=["GET"])
def api_relatorio_cliente():
    repo, _ = get_repo()
    cliente_q = (request.args.get("cliente") or "").strip().lower()
    data_inicio = request.args.get("data_inicio", "").strip()
    data_fim = request.args.get("data_fim", "").strip()
    status = request.args.get("status", "Todos").strip()

    all_rides = repo.list_rides({"data_inicio": data_inicio, "data_fim": data_fim, "status": status})

    sugestoes = set()
    filtered = []
    for r in all_rides:
        cli = (r.get("cliente") or "").strip()
        ori = (r.get("origem") or "").strip()
        if cli and cli != "*":
            sugestoes.add(cli)
        if ori:
            sugestoes.add(ori)

        if cliente_q:
            if cliente_q not in cli.lower() and cliente_q not in ori.lower():
                continue
        filtered.append(r)

    valor_total = round(sum(r["valor"] for r in filtered), 2)
    valor_pendente = round(sum(r["valor"] for r in filtered if r["status"] == "Pendente"), 2)
    valor_pago = round(sum(r["valor"] for r in filtered if r["status"] == "Pago"), 2)

    return jsonify(
        {
            "items": filtered,
            "clientes_sugeridos": sorted(sugestoes),
            "summary": {
                "total_corridas": len(filtered),
                "valor_total": valor_total,
                "valor_pendente": valor_pendente,
                "valor_pago": valor_pago,
            },
        }
    )


@app.route("/api/motoboys", methods=["GET"])
def api_list_motoboys():
    repo, _ = get_repo()
    data_inicio = request.args.get("data_inicio", "").strip()
    data_fim = request.args.get("data_fim", "").strip()

    motoboys = repo.list_motoboys()
    rides = repo.list_rides({"data_inicio": data_inicio, "data_fim": data_fim})

    stats: dict[str, dict] = defaultdict(
        lambda: {"total_corridas": 0, "valor_bruto": 0.0, "valor_motoboy": 0.0, "valor_empresa": 0.0, "pendentes": 0}
    )
    for r in rides:
        mb = (r.get("motoboy") or "").strip().upper()
        if not mb:
            continue
        s = stats[mb]
        s["total_corridas"] += 1
        s["valor_bruto"] = round(s["valor_bruto"] + r["valor"], 2)
        s["valor_motoboy"] = round(s["valor_motoboy"] + r["valor_motoboy"], 2)
        s["valor_empresa"] = round(s["valor_empresa"] + r["valor_empresa"], 2)
        if r["status"] == "Pendente":
            s["pendentes"] += 1

    result = []
    known_names = set()
    for m in motoboys:
        name = str(m["nome"]).upper()
        known_names.add(name)
        s = stats[name]
        result.append({**m, **s})

    # Inclui motoboys que aparecem em corridas mas ainda não foram formalmente cadastrados
    for name, s in stats.items():
        if name not in known_names:
            result.append(
                {
                    "id": "",
                    "nome": name,
                    "telefone": "",
                    "percentual_repasse": 75.0,
                    "ativo": "Sim",
                    "data_cadastro": "",
                    **s,
                }
            )

    result.sort(key=lambda x: x["total_corridas"], reverse=True)
    return jsonify({"items": result})


@app.route("/api/motoboys/acerto", methods=["GET"])
def api_motoboys_acerto():
    repo, _ = get_repo()
    data_inicio = request.args.get("data_inicio", "").strip()
    data_fim = request.args.get("data_fim", "").strip()
    repasse_status = request.args.get("repasse_status", "Pendente").strip()
    motoboy_filter = request.args.get("motoboy", "").strip()

    rides = repo.list_rides(
        {
            "data_inicio": data_inicio,
            "data_fim": data_fim,
            "motoboy": motoboy_filter,
            "repasse_status": repasse_status,
        }
    )

    methods = repo.list_payment_methods()
    abate_methods = {
        str(m.get("nome", "")).strip().upper()
        for m in methods
        if str(m.get("abate_fechamento", "Não")) == "Sim"
    }
    abate_methods.add("PIX - MOTOBOY")

    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in rides:
        mb = (r.get("motoboy") or "").strip().upper()
        if not mb:
            continue
        effective_baixa = (r.get("forma_baixa") or r.get("forma_pagamento") or "").strip().upper()
        abate = effective_baixa in abate_methods
        impacto = -round(r["valor_empresa"], 2) if abate else round(r["valor_motoboy"], 2)
        r_copy = {**r, "abate_fechamento": abate, "impacto_fechamento": impacto}
        grouped[mb].append(r_copy)

    items = []
    total_a_pagar = 0.0
    total_ja_pago = 0.0
    qtd_corridas_total = 0

    for mb, mb_rides in grouped.items():
        pend_rides = [r for r in mb_rides if (r.get("repasse_status") or "Pendente") == "Pendente"]
        paid_rides = [r for r in mb_rides if (r.get("repasse_status") or "Pendente") == "Pago"]

        credito_repasse = round(sum(r["impacto_fechamento"] for r in pend_rides if r["impacto_fechamento"] > 0), 2)
        abatimento_fechamento = round(sum(abs(r["impacto_fechamento"]) for r in pend_rides if r["impacto_fechamento"] < 0), 2)
        val_a_pagar = round(credito_repasse - abatimento_fechamento, 2)
        val_ja_pago = round(sum(r["impacto_fechamento"] for r in paid_rides), 2)
        val_bruto = round(sum(r["valor"] for r in mb_rides), 2)

        total_a_pagar = round(total_a_pagar + val_a_pagar, 2)
        total_ja_pago = round(total_ja_pago + val_ja_pago, 2)
        qtd_corridas_total += len(mb_rides)

        items.append(
            {
                "motoboy": mb,
                "qtd_corridas": len(mb_rides),
                "qtd_pendentes_repasse": len(pend_rides),
                "valor_bruto": val_bruto,
                "credito_repasse": credito_repasse,
                "abatimento_fechamento": abatimento_fechamento,
                "valor_a_pagar": val_a_pagar,
                "valor_ja_pago": val_ja_pago,
                "pendente_ride_ids": [r["id"] for r in pend_rides],
                "corridas": mb_rides,
            }
        )

    items.sort(key=lambda x: (x["valor_a_pagar"], x["qtd_corridas"]), reverse=True)
    return jsonify(
        {
            "items": items,
            "summary": {
                "total_a_pagar": total_a_pagar,
                "total_ja_pago": total_ja_pago,
                "qtd_motoboys_pendentes": sum(1 for i in items if i["valor_a_pagar"] > 0),
                "qtd_corridas": qtd_corridas_total,
            },
        }
    )


@app.route("/api/motoboys/acerto", methods=["POST"])
def api_motoboys_acerto_pagar():
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    ride_ids = data.get("ride_ids") or []
    data_repasse = data.get("data_repasse") or date.today().isoformat()
    repasse_status = data.get("repasse_status") or "Pago"
    count = repo.settle_motoboy_rides(ride_ids, data_repasse=data_repasse, repasse_status=repasse_status)
    return jsonify({"ok": True, "updated": count})


@app.route("/api/motoboys", methods=["POST"])
def api_create_motoboy():
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    try:
        item = repo.create_motoboy(data)
        return jsonify(item), 201
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/motoboys/<item_id>", methods=["PUT"])
def api_update_motoboy(item_id: str):
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    try:
        item = repo.update_motoboy(item_id, data)
        return jsonify(item)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404


@app.route("/api/formas-pagamento", methods=["GET"])
def api_list_formas():
    repo, _ = get_repo()
    return jsonify({"items": repo.list_payment_methods()})


@app.route("/api/formas-pagamento", methods=["POST"])
def api_create_forma():
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    try:
        item = repo.create_payment_method(data)
        return jsonify(item), 201
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/formas-pagamento/<item_id>", methods=["PUT"])
def api_update_forma(item_id: str):
    repo, _ = get_repo()
    data = request.get_json(force=True) or {}
    try:
        item = repo.update_payment_method(item_id, data)
        return jsonify(item)
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404


def find_free_port(preferred: int = 5050) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


if __name__ == "__main__":
    port = int(os.getenv("PORT", str(find_free_port(5050))))
    url = f"http://127.0.0.1:{port}"
    print(f"Potência Express rodando em {url} (feche esta janela para encerrar)")
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
