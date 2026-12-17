import sqlite3
import threading
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from config import DATA_DIR

CORRIDAS_HEADERS = [
    "id",
    "data",
    "origem",
    "destino",
    "valor",
    "valor_motoboy",
    "valor_empresa",
    "forma_pagamento",
    "motoboy",
    "cliente",
    "status",
    "data_baixa",
    "observacao",
    "repasse_status",
    "data_repasse",
    "forma_baixa",
    "destinatario",
]

MOTOBOYS_HEADERS = [
    "id",
    "nome",
    "telefone",
    "percentual_repasse",
    "ativo",
    "data_cadastro",
]

FORMAS_PG_HEADERS = [
    "id",
    "nome",
    "gera_pendencia",
    "ativo",
    "abate_fechamento",
]

DEFAULT_FORMAS_PG = [
    {"id": "fp-fiado", "nome": "FIADO", "gera_pendencia": "Sim", "ativo": "Sim", "abate_fechamento": "Não"},
    {"id": "fp-dinheiro", "nome": "DINHEIRO", "gera_pendencia": "Não", "ativo": "Sim", "abate_fechamento": "Não"},
    {"id": "fp-pix", "nome": "PIX", "gera_pendencia": "Não", "ativo": "Sim", "abate_fechamento": "Não"},
    {"id": "fp-pix-potencia", "nome": "PIX - POTÊNCIA", "gera_pendencia": "Não", "ativo": "Sim", "abate_fechamento": "Não"},
    {"id": "fp-pix-motoboy", "nome": "PIX - MOTOBOY", "gera_pendencia": "Não", "ativo": "Sim", "abate_fechamento": "Sim"},
    {"id": "fp-cartao", "nome": "CARTÃO", "gera_pendencia": "Não", "ativo": "Sim", "abate_fechamento": "Não"},
]


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).replace("R$", "").replace(",", ".").strip())
    except ValueError:
        return default


def resolve_debtor_name(ride: dict) -> str:
    cliente = (ride.get("cliente") or "").strip()
    if cliente and cliente != "*":
        return cliente
    origem = (ride.get("origem") or "").strip()
    return origem if origem else "Sem identificação"


def compute_splits(valor: float, pct_motoboy: float = 75.0) -> tuple[float, float]:
    v = round(_to_float(valor, 0.0), 2)
    pct = max(0.0, min(100.0, _to_float(pct_motoboy, 75.0)))
    v_moto = round(v * (pct / 100.0), 2)
    v_emp = round(v - v_moto, 2)
    return v_moto, v_emp


class SQLiteRepository:
    """Armazenamento local em SQLite (modo demonstração e cache rápido)."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or (DATA_DIR / "corridas.db")
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS corridas (
                    id TEXT PRIMARY KEY,
                    data TEXT NOT NULL,
                    origem TEXT NOT NULL,
                    destino TEXT NOT NULL,
                    valor REAL NOT NULL,
                    valor_motoboy REAL NOT NULL,
                    valor_empresa REAL NOT NULL,
                    forma_pagamento TEXT NOT NULL,
                    motoboy TEXT NOT NULL,
                    cliente TEXT DEFAULT '',
                    status TEXT NOT NULL,
                    data_baixa TEXT DEFAULT '',
                    observacao TEXT DEFAULT '',
                    repasse_status TEXT DEFAULT 'Pendente',
                    data_repasse TEXT DEFAULT '',
                    forma_baixa TEXT DEFAULT '',
                    destinatario TEXT DEFAULT ''
                )
                """
            )
            cols = {r[1] for r in conn.execute("PRAGMA table_info(corridas)").fetchall()}
            if "repasse_status" not in cols:
                conn.execute("ALTER TABLE corridas ADD COLUMN repasse_status TEXT DEFAULT 'Pendente'")
            if "data_repasse" not in cols:
                conn.execute("ALTER TABLE corridas ADD COLUMN data_repasse TEXT DEFAULT ''")
            if "forma_baixa" not in cols:
                conn.execute("ALTER TABLE corridas ADD COLUMN forma_baixa TEXT DEFAULT ''")
            if "destinatario" not in cols:
                conn.execute("ALTER TABLE corridas ADD COLUMN destinatario TEXT DEFAULT ''")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_corridas_data ON corridas(data)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_corridas_status ON corridas(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_corridas_motoboy ON corridas(motoboy)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_corridas_repasse ON corridas(repasse_status)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS motoboys (
                    id TEXT PRIMARY KEY,
                    nome TEXT NOT NULL UNIQUE,
                    telefone TEXT DEFAULT '',
                    percentual_repasse REAL DEFAULT 75.0,
                    ativo TEXT DEFAULT 'Sim',
                    data_cadastro TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS formas_pagamento (
                    id TEXT PRIMARY KEY,
                    nome TEXT NOT NULL UNIQUE,
                    gera_pendencia TEXT DEFAULT 'Não',
                    ativo TEXT DEFAULT 'Sim',
                    abate_fechamento TEXT DEFAULT 'Não'
                )
                """
            )
            fp_cols = {r[1] for r in conn.execute("PRAGMA table_info(formas_pagamento)").fetchall()}
            if "abate_fechamento" not in fp_cols:
                conn.execute("ALTER TABLE formas_pagamento ADD COLUMN abate_fechamento TEXT DEFAULT 'Não'")
            existing_fp = conn.execute("SELECT COUNT(*) FROM formas_pagamento").fetchone()[0]
            if existing_fp == 0:
                for fp in DEFAULT_FORMAS_PG:
                    conn.execute(
                        "INSERT INTO formas_pagamento (id, nome, gera_pendencia, ativo, abate_fechamento) VALUES (?, ?, ?, ?, ?)",
                        (fp["id"], fp["nome"], fp["gera_pendencia"], fp["ativo"], fp["abate_fechamento"]),
                    )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO formas_pagamento (id, nome, gera_pendencia, ativo, abate_fechamento) VALUES (?, ?, 'Não', 'Sim', 'Sim')",
                    ("fp-pix-motoboy", "PIX - MOTOBOY"),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO formas_pagamento (id, nome, gera_pendencia, ativo, abate_fechamento) VALUES (?, ?, 'Não', 'Sim', 'Não')",
                    ("fp-pix-potencia", "PIX - POTÊNCIA"),
                )

    # --- Formas de Pagamento ---
    def list_payment_methods(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM formas_pagamento ORDER BY nome").fetchall()
            return [dict(r) for r in rows]

    def create_payment_method(self, data: dict) -> dict:
        nome = (data.get("nome") or "").strip().upper()
        if not nome:
            raise ValueError("Nome da forma de pagamento é obrigatório.")
        item = {
            "id": new_id("fp-"),
            "nome": nome,
            "gera_pendencia": "Sim" if str(data.get("gera_pendencia", "Não")).lower() in ("sim", "true", "1") else "Não",
            "ativo": "Sim" if str(data.get("ativo", "Sim")).lower() in ("sim", "true", "1") else "Não",
            "abate_fechamento": "Sim" if str(data.get("abate_fechamento", "Não")).lower() in ("sim", "true", "1") else "Não",
        }
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO formas_pagamento (id, nome, gera_pendencia, ativo, abate_fechamento) VALUES (?, ?, ?, ?, ?)",
                (item["id"], item["nome"], item["gera_pendencia"], item["ativo"], item["abate_fechamento"]),
            )
        return item

    def update_payment_method(self, item_id: str, data: dict) -> dict:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM formas_pagamento WHERE id = ?", (item_id,)).fetchone()
            if not row:
                raise KeyError("Forma de pagamento não encontrada.")
            updated = {
                "id": item_id,
                "nome": (data.get("nome") or row["nome"]).strip().upper(),
                "gera_pendencia": "Sim" if str(data.get("gera_pendencia", row["gera_pendencia"])).lower() in ("sim", "true", "1") else "Não",
                "ativo": "Sim" if str(data.get("ativo", row["ativo"])).lower() in ("sim", "true", "1") else "Não",
                "abate_fechamento": "Sim" if str(data.get("abate_fechamento", row["abate_fechamento"] if "abate_fechamento" in row.keys() else "Não")).lower() in ("sim", "true", "1") else "Não",
            }
            conn.execute(
                "UPDATE formas_pagamento SET nome=?, gera_pendencia=?, ativo=?, abate_fechamento=? WHERE id=?",
                (updated["nome"], updated["gera_pendencia"], updated["ativo"], updated["abate_fechamento"], item_id),
            )
        return updated

    # --- Motoboys ---
    def list_motoboys(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM motoboys ORDER BY nome").fetchall()
            return [dict(r) for r in rows]

    def create_motoboy(self, data: dict) -> dict:
        nome = (data.get("nome") or "").strip().upper()
        if not nome:
            raise ValueError("Nome do motoboy é obrigatório.")
        item = {
            "id": new_id("mb-"),
            "nome": nome,
            "telefone": (data.get("telefone") or "").strip(),
            "percentual_repasse": _to_float(data.get("percentual_repasse"), 75.0),
            "ativo": "Sim" if str(data.get("ativo", "Sim")).lower() in ("sim", "true", "1") else "Não",
            "data_cadastro": data.get("data_cadastro") or date.today().isoformat(),
        }
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO motoboys (id, nome, telefone, percentual_repasse, ativo, data_cadastro)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    item["id"],
                    item["nome"],
                    item["telefone"],
                    item["percentual_repasse"],
                    item["ativo"],
                    item["data_cadastro"],
                ),
            )
        return item

    def update_motoboy(self, item_id: str, data: dict) -> dict:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM motoboys WHERE id = ?", (item_id,)).fetchone()
            if not row:
                raise KeyError("Motoboy não encontrado.")
            updated = {
                "id": item_id,
                "nome": (data.get("nome") or row["nome"]).strip().upper(),
                "telefone": (data.get("telefone") if data.get("telefone") is not None else row["telefone"]).strip(),
                "percentual_repasse": _to_float(
                    data.get("percentual_repasse"), row["percentual_repasse"]
                ),
                "ativo": "Sim" if str(data.get("ativo", row["ativo"])).lower() in ("sim", "true", "1") else "Não",
                "data_cadastro": row["data_cadastro"],
            }
            conn.execute(
                """
                UPDATE motoboys SET nome=?, telefone=?, percentual_repasse=?, ativo=? WHERE id=?
                """,
                (
                    updated["nome"],
                    updated["telefone"],
                    updated["percentual_repasse"],
                    updated["ativo"],
                    item_id,
                ),
            )
        return updated

    def get_motoboy_pct(self, motoboy_nome: str) -> float:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT percentual_repasse FROM motoboys WHERE UPPER(nome) = UPPER(?)",
                (motoboy_nome.strip(),),
            ).fetchone()
            return float(row["percentual_repasse"]) if row else 75.0

    # --- Corridas ---
    def list_rides(self, filters: dict | None = None) -> list[dict]:
        filters = filters or {}
        clauses = ["1=1"]
        params: list[Any] = []

        if filters.get("data_inicio"):
            clauses.append("data >= ?")
            params.append(filters["data_inicio"])
        if filters.get("data_fim"):
            clauses.append("data <= ?")
            params.append(filters["data_fim"])
        if filters.get("status") and filters["status"] != "Todos":
            clauses.append("status = ?")
            params.append(filters["status"])
        if filters.get("repasse_status") and filters["repasse_status"] != "Todos":
            clauses.append("COALESCE(NULLIF(repasse_status, ''), 'Pendente') = ?")
            params.append(filters["repasse_status"])
        if filters.get("motoboy"):
            clauses.append("UPPER(motoboy) = UPPER(?)")
            params.append(filters["motoboy"].strip())
        if filters.get("cliente"):
            qc = f"%{filters['cliente'].strip()}%"
            clauses.append("(UPPER(cliente) LIKE UPPER(?) OR UPPER(origem) LIKE UPPER(?))")
            params.extend([qc, qc])
        if filters.get("forma_pagamento"):
            clauses.append("UPPER(forma_pagamento) = UPPER(?)")
            params.append(filters["forma_pagamento"].strip())
        if filters.get("busca"):
            q = f"%{filters['busca'].strip()}%"
            clauses.append("(origem LIKE ? OR destino LIKE ? OR cliente LIKE ? OR motoboy LIKE ? OR destinatario LIKE ?)")
            params.extend([q, q, q, q, q])

        sql = f"SELECT * FROM corridas WHERE {' AND '.join(clauses)} ORDER BY data DESC, rowid DESC"
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def create_ride(self, data: dict) -> dict:
        valor = _to_float(data.get("valor"), 0.0)
        motoboy = (data.get("motoboy") or "").strip().upper()
        pct = self.get_motoboy_pct(motoboy) if motoboy else 75.0
        v_moto, v_emp = compute_splits(valor, pct)

        status = data.get("status") or "Pago"
        data_baixa = data.get("data_baixa") or (date.today().isoformat() if status == "Pago" else "")

        item = {
            "id": data.get("id") or new_id("c-"),
            "data": (data.get("data") or date.today().isoformat())[:10],
            "origem": (data.get("origem") or "").strip().upper(),
            "destino": (data.get("destino") or "").strip().upper(),
            "valor": round(valor, 2),
            "valor_motoboy": v_moto,
            "valor_empresa": v_emp,
            "forma_pagamento": (data.get("forma_pagamento") or "DINHEIRO").strip().upper(),
            "motoboy": motoboy,
            "cliente": (data.get("cliente") or "").strip().upper(),
            "status": status,
            "data_baixa": data_baixa,
            "observacao": (data.get("observacao") or "").strip(),
            "repasse_status": data.get("repasse_status") or "Pendente",
            "data_repasse": data.get("data_repasse") or "",
            "forma_baixa": (data.get("forma_baixa") or "").strip().upper(),
            "destinatario": (data.get("destinatario") or "").strip().upper(),
        }
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO corridas (
                    id, data, origem, destino, valor, valor_motoboy, valor_empresa,
                    forma_pagamento, motoboy, cliente, status, data_baixa, observacao,
                    repasse_status, data_repasse, forma_baixa, destinatario
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tuple(item[h] for h in CORRIDAS_HEADERS),
            )
        return item

    def update_ride(self, ride_id: str, data: dict) -> dict:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM corridas WHERE id = ?", (ride_id,)).fetchone()
            if not row:
                raise KeyError("Corrida não encontrada.")
            existing = dict(row)
            valor = _to_float(data.get("valor"), existing["valor"])
            motoboy = (data.get("motoboy") if data.get("motoboy") is not None else existing["motoboy"]).strip().upper()
            pct = self.get_motoboy_pct(motoboy) if motoboy else 75.0
            v_moto, v_emp = compute_splits(valor, pct)

            status = data.get("status") or existing["status"]
            data_baixa = data.get("data_baixa") if data.get("data_baixa") is not None else existing["data_baixa"]
            if status == "Pago" and not data_baixa:
                data_baixa = date.today().isoformat()
            elif status == "Pendente":
                data_baixa = ""

            updated = {
                "id": ride_id,
                "data": (data.get("data") or existing["data"])[:10],
                "origem": (data.get("origem") if data.get("origem") is not None else existing["origem"]).strip().upper(),
                "destino": (data.get("destino") if data.get("destino") is not None else existing["destino"]).strip().upper(),
                "valor": round(valor, 2),
                "valor_motoboy": v_moto,
                "valor_empresa": v_emp,
                "forma_pagamento": (data.get("forma_pagamento") or existing["forma_pagamento"]).strip().upper(),
                "motoboy": motoboy,
                "cliente": (data.get("cliente") if data.get("cliente") is not None else existing["cliente"]).strip().upper(),
                "status": status,
                "data_baixa": data_baixa,
                "observacao": (data.get("observacao") if data.get("observacao") is not None else existing["observacao"]).strip(),
                "repasse_status": data.get("repasse_status") or existing.get("repasse_status") or "Pendente",
                "data_repasse": data.get("data_repasse") if data.get("data_repasse") is not None else (existing.get("data_repasse") or ""),
                "forma_baixa": (data.get("forma_baixa") if data.get("forma_baixa") is not None else (existing.get("forma_baixa") or "")).strip().upper(),
                "destinatario": (data.get("destinatario") if data.get("destinatario") is not None else (existing.get("destinatario") or "")).strip().upper(),
            }
            conn.execute(
                """
                UPDATE corridas SET
                    data=?, origem=?, destino=?, valor=?, valor_motoboy=?, valor_empresa=?,
                    forma_pagamento=?, motoboy=?, cliente=?, status=?, data_baixa=?, observacao=?,
                    repasse_status=?, data_repasse=?, forma_baixa=?, destinatario=?
                WHERE id=?
                """,
                (
                    updated["data"],
                    updated["origem"],
                    updated["destino"],
                    updated["valor"],
                    updated["valor_motoboy"],
                    updated["valor_empresa"],
                    updated["forma_pagamento"],
                    updated["motoboy"],
                    updated["cliente"],
                    updated["status"],
                    updated["data_baixa"],
                    updated["observacao"],
                    updated["repasse_status"],
                    updated["data_repasse"],
                    updated["forma_baixa"],
                    updated["destinatario"],
                    ride_id,
                ),
            )
        return updated

    def delete_ride(self, ride_id: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM corridas WHERE id = ?", (ride_id,))

    def settle_rides(self, ride_ids: list[str], forma_pagamento: str | None = None, data_baixa: str | None = None) -> int:
        if not ride_ids:
            return 0
        dt = data_baixa or date.today().isoformat()
        placeholders = ",".join("?" for _ in ride_ids)
        with self._conn() as conn:
            if forma_pagamento:
                cur = conn.execute(
                    f"UPDATE corridas SET status='Pago', data_baixa=?, forma_baixa=? WHERE id IN ({placeholders})",
                    [dt, forma_pagamento.strip().upper(), *ride_ids],
                )
            else:
                cur = conn.execute(
                    f"UPDATE corridas SET status='Pago', data_baixa=? WHERE id IN ({placeholders})",
                    [dt, *ride_ids],
                )
            return cur.rowcount

    def bulk_update_rides(self, ride_ids: list[str], updates: dict) -> int:
        if not ride_ids or not updates:
            return 0
        allowed = {"origem", "destino", "cliente", "destinatario", "motoboy", "forma_pagamento", "forma_baixa", "status"}
        set_clauses = []
        params: list[Any] = []
        for k, v in updates.items():
            if k not in allowed or v is None:
                continue
            val = str(v).strip()
            if k != "status":
                val = val.upper()
            set_clauses.append(f"{k} = ?")
            params.append(val)
        if updates.get("status") == "Pago":
            set_clauses.append("data_baixa = CASE WHEN data_baixa = '' THEN ? ELSE data_baixa END")
            params.append(date.today().isoformat())
        elif updates.get("status") == "Pendente":
            set_clauses.append("data_baixa = ''")
        if not set_clauses:
            return 0
        placeholders = ",".join("?" for _ in ride_ids)
        with self._conn() as conn:
            cur = conn.execute(
                f"UPDATE corridas SET {', '.join(set_clauses)} WHERE id IN ({placeholders})",
                [*params, *ride_ids],
            )
            return cur.rowcount

    def bulk_delete_rides(self, ride_ids: list[str]) -> int:
        if not ride_ids:
            return 0
        placeholders = ",".join("?" for _ in ride_ids)
        with self._conn() as conn:
            cur = conn.execute(f"DELETE FROM corridas WHERE id IN ({placeholders})", ride_ids)
            return cur.rowcount

    def list_distinct_field_values(self, field: str) -> list[dict]:
        allowed = {"origem", "destino", "cliente", "destinatario", "motoboy", "forma_pagamento", "forma_baixa"}
        if field not in allowed:
            raise ValueError("Campo inválido para agrupamento.")
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {field} AS valor, COUNT(*) AS qtd FROM corridas WHERE {field} != '' GROUP BY {field} ORDER BY qtd DESC, valor ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def rename_field_values(self, field: str, old_values: list[str], new_value: str) -> int:
        allowed = {"origem", "destino", "cliente", "destinatario", "motoboy", "forma_pagamento", "forma_baixa"}
        if field not in allowed:
            raise ValueError("Campo inválido para renomeação.")
        clean_new = (new_value or "").strip().upper()
        if not old_values:
            return 0
        placeholders = ",".join("?" for _ in old_values)
        with self._conn() as conn:
            cur = conn.execute(
                f"UPDATE corridas SET {field} = ? WHERE {field} IN ({placeholders})",
                [clean_new, *old_values],
            )
            if field == "motoboy" and clean_new:
                conn.execute(
                    "INSERT OR IGNORE INTO motoboys (id, nome, telefone, percentual_repasse, ativo, data_cadastro) VALUES (?, ?, '', 75.0, 'Sim', ?)",
                    (new_id("mb-"), clean_new, date.today().isoformat()),
                )
            elif field == "forma_pagamento" and clean_new:
                gera = "Sim" if clean_new == "FIADO" else "Não"
                conn.execute(
                    "INSERT OR IGNORE INTO formas_pagamento (id, nome, gera_pendencia, ativo, abate_fechamento) VALUES (?, ?, ?, 'Sim', 'Não')",
                    (new_id("fp-"), clean_new, gera),
                )
            return cur.rowcount

    def settle_motoboy_rides(self, ride_ids: list[str], data_repasse: str | None = None, repasse_status: str = "Pago") -> int:
        if not ride_ids:
            return 0
        dt = (data_repasse or date.today().isoformat()) if repasse_status == "Pago" else ""
        placeholders = ",".join("?" for _ in ride_ids)
        with self._conn() as conn:
            cur = conn.execute(
                f"UPDATE corridas SET repasse_status=?, data_repasse=? WHERE id IN ({placeholders})",
                [repasse_status, dt, *ride_ids],
            )
            return cur.rowcount

    def bulk_insert_rides(self, rides: list[dict], replace_existing: bool = False) -> int:
        with self._conn() as conn:
            if replace_existing:
                conn.execute("DELETE FROM corridas")
            conn.executemany(
                """
                INSERT OR IGNORE INTO corridas (
                    id, data, origem, destino, valor, valor_motoboy, valor_empresa,
                    forma_pagamento, motoboy, cliente, status, data_baixa, observacao,
                    repasse_status, data_repasse, forma_baixa, destinatario
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [tuple(r.get(h, "Pendente" if h == "repasse_status" else "") for h in CORRIDAS_HEADERS) for r in rides],
            )
        return len(rides)

    def ensure_motoboys_and_methods(self, motoboys: set[str], methods: set[str]) -> None:
        today = date.today().isoformat()
        with self._conn() as conn:
            for m in sorted(motoboys):
                if m:
                    conn.execute(
                        "INSERT OR IGNORE INTO motoboys (id, nome, telefone, percentual_repasse, ativo, data_cadastro) VALUES (?, ?, '', 75.0, 'Sim', ?)",
                        (new_id("mb-"), m, today),
                    )
            for fp in sorted(methods):
                if fp:
                    gera = "Sim" if fp == "FIADO" else "Não"
                    conn.execute(
                        "INSERT OR IGNORE INTO formas_pagamento (id, nome, gera_pendencia, ativo) VALUES (?, ?, ?, 'Sim')",
                        (new_id("fp-"), fp, gera),
                    )


class GoogleSheetsRepository:
    """Armazenamento direto no Google Sheets usando Conta de Serviço + cache em memória."""

    SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

    def __init__(self, credentials_file: str, spreadsheet_id: str):
        self.credentials_file = credentials_file
        self.spreadsheet_id = spreadsheet_id
        self._cache: dict[str, list[dict]] = {}
        self._ws_cache: dict[str, gspread.Worksheet] = {}
        self._lock = threading.Lock()
        self._client: gspread.Client | None = None
        self._sheet: gspread.Spreadsheet | None = None

    def _get_spreadsheet(self) -> gspread.Spreadsheet:
        if self._sheet is None:
            creds = Credentials.from_service_account_file(self.credentials_file, scopes=self.SCOPES)
            self._client = gspread.authorize(creds)
            self._sheet = self._client.open_by_key(self.spreadsheet_id)
        return self._sheet

    def _ws(self, tab_name: str) -> gspread.Worksheet:
        if tab_name not in self._ws_cache:
            self._ws_cache[tab_name] = self._get_spreadsheet().worksheet(tab_name)
        return self._ws_cache[tab_name]

    def invalidate_cache(self) -> None:
        with self._lock:
            self._cache.clear()
            self._ws_cache.clear()

    def ensure_structure(self) -> dict:
        sh = self._get_spreadsheet()
        existing = {ws.title: ws for ws in sh.worksheets()}
        created = []

        specs = [
            ("Corridas", CORRIDAS_HEADERS),
            ("Motoboys", MOTOBOYS_HEADERS),
            ("FormasPagamento", FORMAS_PG_HEADERS),
        ]
        for title, headers in specs:
            if title not in existing:
                ws = sh.add_worksheet(title=title, rows=1000, cols=len(headers))
                ws.append_row(headers, value_input_option="USER_ENTERED")
                existing[title] = ws
                created.append(title)
            else:
                ws = existing[title]
                first_row = ws.row_values(1)
                if not first_row:
                    ws.append_row(headers, value_input_option="USER_ENTERED")
                elif len(first_row) < len(headers):
                    missing = [h for h in headers if h not in first_row]
                    if missing:
                        ws.update("A1", [first_row + missing], value_input_option="USER_ENTERED")

        # Seed default payment methods if empty
        fp_ws = existing["FormasPagamento"]
        if len(fp_ws.get_all_values()) <= 1:
            fp_ws.append_rows(
                [[fp[h] for h in FORMAS_PG_HEADERS] for fp in DEFAULT_FORMAS_PG],
                value_input_option="USER_ENTERED",
            )

        self.invalidate_cache()
        return {"title": sh.title, "created_tabs": created}

    def _read_tab(self, tab_name: str) -> list[dict]:
        with self._lock:
            if tab_name in self._cache:
                return self._cache[tab_name]
            ws = self._ws(tab_name)
            records = ws.get_all_records()
            self._cache[tab_name] = records
            return records

    # --- Formas de Pagamento ---
    def list_payment_methods(self) -> list[dict]:
        rows = self._read_tab("FormasPagamento")
        return sorted(rows, key=lambda r: str(r.get("nome", "")))

    def create_payment_method(self, data: dict) -> dict:
        nome = (data.get("nome") or "").strip().upper()
        if not nome:
            raise ValueError("Nome da forma de pagamento é obrigatório.")
        item = {
            "id": new_id("fp-"),
            "nome": nome,
            "gera_pendencia": "Sim" if str(data.get("gera_pendencia", "Não")).lower() in ("sim", "true", "1") else "Não",
            "ativo": "Sim" if str(data.get("ativo", "Sim")).lower() in ("sim", "true", "1") else "Não",
            "abate_fechamento": "Sim" if str(data.get("abate_fechamento", "Não")).lower() in ("sim", "true", "1") else "Não",
        }
        ws = self._ws("FormasPagamento")
        ws.append_row([item[h] for h in FORMAS_PG_HEADERS], value_input_option="USER_ENTERED")
        with self._lock:
            if "FormasPagamento" in self._cache:
                self._cache["FormasPagamento"].append(dict(item))
        return item

    def update_payment_method(self, item_id: str, data: dict) -> dict:
        rows = self._read_tab("FormasPagamento")
        ws = self._ws("FormasPagamento")
        for idx, row in enumerate(rows, start=2):
            if str(row.get("id")) == item_id:
                updated = {
                    "id": item_id,
                    "nome": (data.get("nome") or row["nome"]).strip().upper(),
                    "gera_pendencia": "Sim" if str(data.get("gera_pendencia", row["gera_pendencia"])).lower() in ("sim", "true", "1") else "Não",
                    "ativo": "Sim" if str(data.get("ativo", row["ativo"])).lower() in ("sim", "true", "1") else "Não",
                    "abate_fechamento": "Sim" if str(data.get("abate_fechamento", row.get("abate_fechamento", "Não"))).lower() in ("sim", "true", "1") else "Não",
                }
                ws.update(f"A{idx}:E{idx}", [[updated[h] for h in FORMAS_PG_HEADERS]], value_input_option="USER_ENTERED")
                with self._lock:
                    rows[idx - 2] = dict(updated)
                return updated
        raise KeyError("Forma de pagamento não encontrada.")

    # --- Motoboys ---
    def list_motoboys(self) -> list[dict]:
        rows = self._read_tab("Motoboys")
        for r in rows:
            r["percentual_repasse"] = _to_float(r.get("percentual_repasse"), 75.0)
        return sorted(rows, key=lambda r: str(r.get("nome", "")))

    def create_motoboy(self, data: dict) -> dict:
        nome = (data.get("nome") or "").strip().upper()
        if not nome:
            raise ValueError("Nome do motoboy é obrigatório.")
        item = {
            "id": new_id("mb-"),
            "nome": nome,
            "telefone": (data.get("telefone") or "").strip(),
            "percentual_repasse": _to_float(data.get("percentual_repasse"), 75.0),
            "ativo": "Sim" if str(data.get("ativo", "Sim")).lower() in ("sim", "true", "1") else "Não",
            "data_cadastro": data.get("data_cadastro") or date.today().isoformat(),
        }
        ws = self._ws("Motoboys")
        ws.append_row([item[h] for h in MOTOBOYS_HEADERS], value_input_option="USER_ENTERED")
        with self._lock:
            if "Motoboys" in self._cache:
                self._cache["Motoboys"].append(dict(item))
        return item

    def update_motoboy(self, item_id: str, data: dict) -> dict:
        rows = self._read_tab("Motoboys")
        ws = self._ws("Motoboys")
        for idx, row in enumerate(rows, start=2):
            if str(row.get("id")) == item_id:
                updated = {
                    "id": item_id,
                    "nome": (data.get("nome") or row["nome"]).strip().upper(),
                    "telefone": (data.get("telefone") if data.get("telefone") is not None else str(row.get("telefone", ""))).strip(),
                    "percentual_repasse": _to_float(data.get("percentual_repasse"), _to_float(row.get("percentual_repasse"), 75.0)),
                    "ativo": "Sim" if str(data.get("ativo", row["ativo"])).lower() in ("sim", "true", "1") else "Não",
                    "data_cadastro": str(row.get("data_cadastro") or date.today().isoformat()),
                }
                ws.update(f"A{idx}:F{idx}", [[updated[h] for h in MOTOBOYS_HEADERS]], value_input_option="USER_ENTERED")
                with self._lock:
                    rows[idx - 2] = dict(updated)
                return updated
        raise KeyError("Motoboy não encontrado.")

    def get_motoboy_pct(self, motoboy_nome: str) -> float:
        for m in self.list_motoboys():
            if str(m.get("nome", "")).strip().upper() == motoboy_nome.strip().upper():
                return _to_float(m.get("percentual_repasse"), 75.0)
        return 75.0

    # --- Corridas ---
    def list_rides(self, filters: dict | None = None) -> list[dict]:
        filters = filters or {}
        rows = self._read_tab("Corridas")
        result = []
        busca = (filters.get("busca") or "").strip().lower()
        for r in rows:
            item = {
                "id": str(r.get("id", "")),
                "data": str(r.get("data", ""))[:10],
                "origem": str(r.get("origem", "")),
                "destino": str(r.get("destino", "")),
                "valor": _to_float(r.get("valor"), 0.0),
                "valor_motoboy": _to_float(r.get("valor_motoboy"), 0.0),
                "valor_empresa": _to_float(r.get("valor_empresa"), 0.0),
                "forma_pagamento": str(r.get("forma_pagamento", "")),
                "motoboy": str(r.get("motoboy", "")),
                "cliente": str(r.get("cliente", "")),
                "status": str(r.get("status", "Pago")),
                "data_baixa": str(r.get("data_baixa", "")),
                "observacao": str(r.get("observacao", "")),
                "repasse_status": str(r.get("repasse_status") or "Pendente"),
                "data_repasse": str(r.get("data_repasse", "")),
                "forma_baixa": str(r.get("forma_baixa", "")),
                "destinatario": str(r.get("destinatario", "")),
            }
            if filters.get("data_inicio") and item["data"] < filters["data_inicio"]:
                continue
            if filters.get("data_fim") and item["data"] > filters["data_fim"]:
                continue
            if filters.get("status") and filters["status"] != "Todos" and item["status"] != filters["status"]:
                continue
            if filters.get("repasse_status") and filters["repasse_status"] != "Todos" and item["repasse_status"] != filters["repasse_status"]:
                continue
            if filters.get("motoboy") and item["motoboy"].upper() != filters["motoboy"].strip().upper():
                continue
            if filters.get("cliente"):
                qc = filters["cliente"].strip().lower()
                if qc not in item["cliente"].lower() and qc not in item["origem"].lower():
                    continue
            if filters.get("forma_pagamento") and item["forma_pagamento"].upper() != filters["forma_pagamento"].strip().upper():
                continue
            if busca:
                hay = f"{item['origem']} {item['destino']} {item['cliente']} {item['motoboy']} {item['destinatario']}".lower()
                if busca not in hay:
                    continue
            result.append(item)

        result.sort(key=lambda x: x["data"], reverse=True)
        return result

    def create_ride(self, data: dict) -> dict:
        valor = _to_float(data.get("valor"), 0.0)
        motoboy = (data.get("motoboy") or "").strip().upper()
        pct = self.get_motoboy_pct(motoboy) if motoboy else 75.0
        v_moto, v_emp = compute_splits(valor, pct)

        status = data.get("status") or "Pago"
        data_baixa = data.get("data_baixa") or (date.today().isoformat() if status == "Pago" else "")

        item = {
            "id": data.get("id") or new_id("c-"),
            "data": (data.get("data") or date.today().isoformat())[:10],
            "origem": (data.get("origem") or "").strip().upper(),
            "destino": (data.get("destino") or "").strip().upper(),
            "valor": round(valor, 2),
            "valor_motoboy": v_moto,
            "valor_empresa": v_emp,
            "forma_pagamento": (data.get("forma_pagamento") or "DINHEIRO").strip().upper(),
            "motoboy": motoboy,
            "cliente": (data.get("cliente") or "").strip().upper(),
            "status": status,
            "data_baixa": data_baixa,
            "observacao": (data.get("observacao") or "").strip(),
            "repasse_status": data.get("repasse_status") or "Pendente",
            "data_repasse": data.get("data_repasse") or "",
            "forma_baixa": (data.get("forma_baixa") or "").strip().upper(),
            "destinatario": (data.get("destinatario") or "").strip().upper(),
        }
        ws = self._ws("Corridas")
        ws.append_row([item[h] for h in CORRIDAS_HEADERS], value_input_option="USER_ENTERED")
        with self._lock:
            if "Corridas" in self._cache:
                self._cache["Corridas"].append(dict(item))
        return item

    def update_ride(self, ride_id: str, data: dict) -> dict:
        rows = self._read_tab("Corridas")
        ws = self._ws("Corridas")
        for idx, row in enumerate(rows, start=2):
            if str(row.get("id")) == ride_id:
                valor = _to_float(data.get("valor"), _to_float(row.get("valor"), 0.0))
                motoboy = (data.get("motoboy") if data.get("motoboy") is not None else str(row.get("motoboy", ""))).strip().upper()
                pct = self.get_motoboy_pct(motoboy) if motoboy else 75.0
                v_moto, v_emp = compute_splits(valor, pct)

                status = data.get("status") or str(row.get("status", "Pago"))
                data_baixa = data.get("data_baixa") if data.get("data_baixa") is not None else str(row.get("data_baixa", ""))
                if status == "Pago" and not data_baixa:
                    data_baixa = date.today().isoformat()
                elif status == "Pendente":
                    data_baixa = ""

                updated = {
                    "id": ride_id,
                    "data": (data.get("data") or str(row.get("data", "")))[:10],
                    "origem": (data.get("origem") if data.get("origem") is not None else str(row.get("origem", ""))).strip().upper(),
                    "destino": (data.get("destino") if data.get("destino") is not None else str(row.get("destino", ""))).strip().upper(),
                    "valor": round(valor, 2),
                    "valor_motoboy": v_moto,
                    "valor_empresa": v_emp,
                    "forma_pagamento": (data.get("forma_pagamento") or str(row.get("forma_pagamento", ""))).strip().upper(),
                    "motoboy": motoboy,
                    "cliente": (data.get("cliente") if data.get("cliente") is not None else str(row.get("cliente", ""))).strip().upper(),
                    "status": status,
                    "data_baixa": data_baixa,
                    "observacao": (data.get("observacao") if data.get("observacao") is not None else str(row.get("observacao", ""))).strip(),
                    "repasse_status": data.get("repasse_status") or str(row.get("repasse_status") or "Pendente"),
                    "data_repasse": data.get("data_repasse") if data.get("data_repasse") is not None else str(row.get("data_repasse", "")),
                    "forma_baixa": (data.get("forma_baixa") if data.get("forma_baixa") is not None else str(row.get("forma_baixa", ""))).strip().upper(),
                    "destinatario": (data.get("destinatario") if data.get("destinatario") is not None else str(row.get("destinatario", ""))).strip().upper(),
                }
                ws.update(f"A{idx}:Q{idx}", [[updated[h] for h in CORRIDAS_HEADERS]], value_input_option="USER_ENTERED")
                with self._lock:
                    rows[idx - 2] = dict(updated)
                return updated
        raise KeyError("Corrida não encontrada.")

    def delete_ride(self, ride_id: str) -> None:
        rows = self._read_tab("Corridas")
        ws = self._ws("Corridas")
        for idx, row in enumerate(rows, start=2):
            if str(row.get("id")) == ride_id:
                ws.delete_rows(idx)
                with self._lock:
                    rows.pop(idx - 2)
                return
        raise KeyError("Corrida não encontrada.")

    def settle_rides(self, ride_ids: list[str], forma_pagamento: str | None = None, data_baixa: str | None = None) -> int:
        if not ride_ids:
            return 0
        target_set = set(ride_ids)
        dt = data_baixa or date.today().isoformat()
        rows = self._read_tab("Corridas")
        ws = self._ws("Corridas")
        batch_updates = []
        count = 0
        for idx, row in enumerate(rows, start=2):
            if str(row.get("id")) in target_set:
                fb = forma_pagamento.strip().upper() if forma_pagamento else str(row.get("forma_baixa", ""))
                batch_updates.append({"range": f"P{idx}", "values": [[fb]]})
                batch_updates.append({"range": f"K{idx}:L{idx}", "values": [["Pago", dt]]})
                row["forma_baixa"] = fb
                row["status"] = "Pago"
                row["data_baixa"] = dt
                count += 1
        if batch_updates:
            ws.batch_update(batch_updates, value_input_option="USER_ENTERED")
        return count

    def settle_motoboy_rides(self, ride_ids: list[str], data_repasse: str | None = None, repasse_status: str = "Pago") -> int:
        if not ride_ids:
            return 0
        target_set = set(ride_ids)
        dt = (data_repasse or date.today().isoformat()) if repasse_status == "Pago" else ""
        rows = self._read_tab("Corridas")
        ws = self._ws("Corridas")
        batch_updates = []
        count = 0
        for idx, row in enumerate(rows, start=2):
            if str(row.get("id")) in target_set:
                batch_updates.append({"range": f"N{idx}:O{idx}", "values": [[repasse_status, dt]]})
                row["repasse_status"] = repasse_status
                row["data_repasse"] = dt
                count += 1
        if batch_updates:
            ws.batch_update(batch_updates, value_input_option="USER_ENTERED")
        return count

    def bulk_update_rides(self, ride_ids: list[str], updates: dict) -> int:
        if not ride_ids or not updates:
            return 0
        target_set = set(ride_ids)
        col_map = {
            "origem": "C",
            "destino": "D",
            "forma_pagamento": "H",
            "motoboy": "I",
            "cliente": "J",
            "status": "K",
            "forma_baixa": "P",
            "destinatario": "Q",
        }
        rows = self._read_tab("Corridas")
        ws = self._ws("Corridas")
        batch_updates = []
        count = 0
        for idx, row in enumerate(rows, start=2):
            if str(row.get("id")) in target_set:
                for k, v in updates.items():
                    if k in col_map and v is not None:
                        val = str(v).strip()
                        if k != "status":
                            val = val.upper()
                        batch_updates.append({"range": f"{col_map[k]}{idx}", "values": [[val]]})
                        row[k] = val
                if updates.get("status") == "Pago" and not row.get("data_baixa"):
                    dt = date.today().isoformat()
                    batch_updates.append({"range": f"L{idx}", "values": [[dt]]})
                    row["data_baixa"] = dt
                elif updates.get("status") == "Pendente":
                    batch_updates.append({"range": f"L{idx}", "values": [[""]]})
                    row["data_baixa"] = ""
                count += 1
        if batch_updates:
            ws.batch_update(batch_updates, value_input_option="USER_ENTERED")
        return count

    def bulk_delete_rides(self, ride_ids: list[str]) -> int:
        if not ride_ids:
            return 0
        target_set = set(ride_ids)
        rows = self._read_tab("Corridas")
        ws = self._ws("Corridas")
        indices = [idx for idx, row in enumerate(rows, start=2) if str(row.get("id")) in target_set]
        for idx in reversed(indices):
            ws.delete_rows(idx)
            with self._lock:
                rows.pop(idx - 2)
        return len(indices)

    def list_distinct_field_values(self, field: str) -> list[dict]:
        allowed = {"origem", "destino", "cliente", "destinatario", "motoboy", "forma_pagamento", "forma_baixa"}
        if field not in allowed:
            raise ValueError("Campo inválido para agrupamento.")
        counts: dict[str, int] = {}
        for r in self.list_rides():
            val = str(r.get(field) or "").strip()
            if val:
                counts[val] = counts.get(val, 0) + 1
        return sorted([{"valor": k, "qtd": v} for k, v in counts.items()], key=lambda x: (-x["qtd"], x["valor"]))

    def rename_field_values(self, field: str, old_values: list[str], new_value: str) -> int:
        allowed = {"origem", "destino", "cliente", "destinatario", "motoboy", "forma_pagamento", "forma_baixa"}
        if field not in allowed:
            raise ValueError("Campo inválido para renomeação.")
        clean_new = (new_value or "").strip().upper()
        old_set = set(old_values)
        col_map = {
            "origem": "C",
            "destino": "D",
            "forma_pagamento": "H",
            "motoboy": "I",
            "cliente": "J",
            "forma_baixa": "P",
            "destinatario": "Q",
        }
        rows = self._read_tab("Corridas")
        ws = self._ws("Corridas")
        batch_updates = []
        count = 0
        for idx, row in enumerate(rows, start=2):
            if str(row.get(field, "")).strip() in old_set:
                batch_updates.append({"range": f"{col_map[field]}{idx}", "values": [[clean_new]]})
                row[field] = clean_new
                count += 1
        if batch_updates:
            ws.batch_update(batch_updates, value_input_option="USER_ENTERED")
        return count

    def bulk_insert_rides(self, rides: list[dict], replace_existing: bool = False) -> int:
        ws = self._get_spreadsheet().worksheet("Corridas")
        if replace_existing:
            ws.clear()
            ws.append_row(CORRIDAS_HEADERS, value_input_option="USER_ENTERED")
        chunk_size = 1000
        for i in range(0, len(rides), chunk_size):
            chunk = [[r[h] for h in CORRIDAS_HEADERS] for r in rides[i : i + chunk_size]]
            ws.append_rows(chunk, value_input_option="USER_ENTERED")
        self.invalidate_cache()
        return len(rides)

    def ensure_motoboys_and_methods(self, motoboys: set[str], methods: set[str]) -> None:
        today = date.today().isoformat()
        existing_mb = {str(m.get("nome", "")).upper() for m in self.list_motoboys()}
        new_mb = [
            [new_id("mb-"), m, "", 75.0, "Sim", today]
            for m in sorted(motoboys)
            if m and m not in existing_mb
        ]
        if new_mb:
            self._get_spreadsheet().worksheet("Motoboys").append_rows(new_mb, value_input_option="USER_ENTERED")

        existing_fp = {str(f.get("nome", "")).upper() for f in self.list_payment_methods()}
        new_fp = [
            [new_id("fp-"), fp, "Sim" if fp == "FIADO" else "Não", "Sim"]
            for fp in sorted(methods)
            if fp and fp not in existing_fp
        ]
        if new_fp:
            self._get_spreadsheet().worksheet("FormasPagamento").append_rows(new_fp, value_input_option="USER_ENTERED")
        self.invalidate_cache()
