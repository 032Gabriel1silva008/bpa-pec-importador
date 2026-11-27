from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.services.firebird_workflow as workflow_module
from app.config import Settings
from app.firebird.sql_builder import build_insert_script, build_write_script
from app.main import create_app
from app.models import ExistingProduction, Patient, ReviewItem, Status
from app.repositories.audit_repository import AuditRepository
from app.repositories.review_repository import ReviewRepository
from app.services.batch_service import (
    QUANTITY_SOURCE,
    BatchService,
    apply_duplicate_quantities,
    summable_duplicate_rows,
)
from app.services.firebird_workflow import FirebirdWorkflow
from app.services.professional_service import ProfessionalRegistry
from app.security import TOKEN
from app.services.sheet_allocator import allocate


ROOT = Path(__file__).parents[1]


def login(client: TestClient) -> None:
    assert client.get("/?token=" + TOKEN, follow_redirects=False).status_code == 303
CPF = "52998224725"
OTHER_CPF = "11144477735"


def _record(cpf=CPF, day="20260720", professional="Ana Profissional Exemplo"):
    return {
        "name": "Paciente Sintético",
        "cpf": cpf,
        "cns": "",
        "birth_date": "01/02/2000",
        "service_date": day,
        "professional": professional,
    }


def _service(outputs: Path) -> BatchService:
    return BatchService(
        ProfessionalRegistry(ROOT / "data" / "profissionais.example.json"),
        ReviewRepository(outputs),
    )


def _pec_batch(service: BatchService):
    records = [
        _record(),
        _record(),
        _record(OTHER_CPF),
        _record(),
        _record(day="20260721"),
    ]
    return service.import_pec_attendances(records, "202607", "2026-07-01", "2026-07-31")


def test_import_still_ignores_duplicates_by_default(tmp_path):
    _, payload = _pec_batch(_service(tmp_path / "outputs"))
    statuses = [item["status"] for item in payload["items"]]
    assert statuses == [
        "REVISAO_INICIAL",
        "IGNORADO_DUPLICIDADE",
        "REVISAO_INICIAL",
        "IGNORADO_DUPLICIDADE",
        "REVISAO_INICIAL",
    ]
    assert all(item["quantity"] == 1 for item in payload["items"])
    assert summable_duplicate_rows(payload) == 2


def test_sum_duplicates_moves_repetitions_into_first_row_quantity_and_can_be_undone(tmp_path):
    service = _service(tmp_path / "outputs")
    batch_id, payload = _pec_batch(service)
    reviews = service.reviews
    preview = reviews.write(batch_id, "previa_firebird.json", {"items": []})

    assert service.set_duplicate_quantity(batch_id, payload["review_sha256"], True) == 2
    assert not preview.exists()

    saved = reviews.read(batch_id, "revisao_planilha.json")
    reviews.verify_hash(saved)
    assert saved["sum_duplicates"] is True
    by_row = {item["row"]: item for item in saved["items"]}
    assert by_row[1]["quantity"] == 3 and by_row[1]["status"] == "REVISAO_INICIAL"
    for row in (2, 4):
        assert by_row[row]["status"] == "SOMADO_NA_QUANTIDADE"
        assert by_row[row]["sources"][QUANTITY_SOURCE] == "1"
        assert "linha 1" in by_row[row]["reason"]
    # Outro paciente e outro dia não são somados.
    assert by_row[3]["quantity"] == 1 and by_row[5]["quantity"] == 1

    with pytest.raises(ValueError, match="mudou"):
        service.set_duplicate_quantity(batch_id, payload["review_sha256"], False)

    assert service.set_duplicate_quantity(batch_id, saved["review_sha256"], False) == 0
    restored = reviews.read(batch_id, "revisao_planilha.json")
    assert restored["sum_duplicates"] is False
    assert [item["status"] for item in restored["items"]] == [item["status"] for item in payload["items"]]
    assert all(item["quantity"] == 1 for item in restored["items"])
    assert all(QUANTITY_SOURCE not in item["sources"] for item in restored["items"])


def test_ignoring_a_summed_row_lowers_the_quantity(tmp_path):
    service = _service(tmp_path / "outputs")
    batch_id, payload = _pec_batch(service)
    service.set_duplicate_quantity(batch_id, payload["review_sha256"], True)
    service.correct_item_cpf(batch_id, 4, ignore=True)
    saved = service.reviews.read(batch_id, "revisao_planilha.json")
    by_row = {item["row"]: item for item in saved["items"]}
    assert by_row[4]["status"] == "IGNORADO_PEC"
    assert by_row[2]["status"] == "SOMADO_NA_QUANTIDADE"
    assert by_row[1]["quantity"] == 2


def test_rows_without_valid_cpf_are_never_summed():
    def row(number, status):
        return ReviewItem(
            row=number, original_identifier="", professional_name="P", professional_cns="P1",
            cbo="225250", cnes="4998782", procedure="0301010072", service_date="20260701",
            informed_birth="", original_cid="", patient=Patient(cpf=""), status=status,
        )

    items = [row(1, Status.REVISAO_INICIAL), row(2, Status.IGNORADO_DUPLICIDADE)]
    assert apply_duplicate_quantities(items, True) == 0
    assert items[0].quantity == 1 and items[1].status == Status.IGNORADO_DUPLICIDADE


def _candidate(row, cpf=CPF, cns="", quantity=1):
    return ReviewItem(
        row=row, original_identifier=cpf, professional_name="P", professional_cns="P1",
        cbo="225250", cnes="4998782", procedure="0301010072", service_date="20260701",
        informed_birth="20000101", original_cid="", quantity=quantity,
        patient=Patient(cpf=cpf, cns=cns), status=Status.PEC_CONFIRMADO,
        sources={"competence": "202607"},
    )


def test_allocator_sums_duplicates_found_only_at_preview_when_enabled():
    first, second = _candidate(1, cns="700000000000006", quantity=2), _candidate(2, cpf=OTHER_CPF, cns="700000000000006")
    allocate([first, second], [], sum_duplicates=True)
    assert first.status == Status.PRONTO_PARA_ADICIONAR and first.quantity == 3
    assert second.status == Status.SOMADO_NA_QUANTIDADE and not second.sheet

    first, second = _candidate(1), _candidate(2)
    allocate([first, second], [])
    assert first.quantity == 1 and second.status == Status.IGNORADO_DUPLICIDADE


def test_quantity_is_not_applied_to_existing_bpa_attendance():
    item = _candidate(1, quantity=3)
    existing = ExistingProduction("P1", "4998782", "225250", "202607", "20260701", "001", "01", CPF, "", "E119")
    allocate([item], [existing], sum_duplicates=True)
    assert item.status == Status.JA_EXISTE_NO_BPA
    assert any("Quantidade 3" in warning for warning in item.warnings)


def _ready(quantity):
    item = _candidate(1, quantity=quantity)
    item.patient = Patient(name="PACIENTE SINTETICO", cpf=CPF, birth_date="20000101", sex="F", ibge="311330")
    item.sheet, item.sequence, item.status = "001", "01", Status.PRONTO_PARA_ADICIONAR
    return item


def test_insert_writes_and_verifies_quantity():
    write, verify = build_insert_script([_ready(3)], "202607").split("COMMIT;")
    assert ",3,'01',NULL,'BPI'" in write
    assert "CAST(PRD_QT_P AS INTEGER)=3" in verify

    write, verify = build_insert_script([_ready(1)], "202607").split("COMMIT;")
    assert ",1,'01',NULL,'BPI'" in write
    assert "CAST(PRD_QT_P AS INTEGER)=1" in verify


@pytest.mark.parametrize("quantity", [0, -1, 1000, "2", True])
def test_invalid_quantity_never_reaches_sql(quantity):
    with pytest.raises(ValueError, match="quantidade"):
        build_insert_script([_ready(quantity)], "202607")


class _PreviewRepository:
    def validate_cids(self, cids):
        return set()

    def validate_professionals_and_procedures(self, items, competence):
        return []

    def patient_matches(self, items):
        return {}

    def existing_production(self, competence, professionals):
        return []

    def manifest(self, competence, professionals):
        return {"total": 0}


def test_preview_keeps_summed_quantity_for_the_write_script(tmp_path, monkeypatch):
    outputs = tmp_path / "outputs"
    service = _service(outputs)
    batch_id, payload = _pec_batch(service)
    service.set_duplicate_quantity(batch_id, payload["review_sha256"], True)
    base = service.reviews.read(batch_id, "revisao_planilha.json")
    items = [ReviewItem.from_dict(raw) for raw in base["items"]]
    for item in items:
        if item.status == Status.REVISAO_INICIAL:
            item.status = Status.PEC_CONFIRMADO
            item.patient.name = "PACIENTE SINTETICO"
            item.patient.birth_date = "20000201"
    service.update_review(batch_id, dict(base, items=[item.to_dict() for item in items]))

    monkeypatch.setattr(workflow_module, "inspect", lambda runner: None)
    workflow = FirebirdWorkflow(
        service.reviews, AuditRepository(outputs), object(), _PreviewRepository(),
        tmp_path / "gbak.exe", tmp_path / "backups", "alvo", "db",
    )
    preview = workflow.preview(batch_id)
    by_row = {item["row"]: item for item in preview["items"]}
    assert by_row[1]["status"] == "PRONTO_PARA_ADICIONAR" and by_row[1]["quantity"] == 3
    assert by_row[2]["status"] == by_row[4]["status"] == "SOMADO_NA_QUANTIDADE"

    ready = [ReviewItem.from_dict(raw) for raw in preview["items"] if raw["status"] == "PRONTO_PARA_ADICIONAR"]
    assert len(ready) == 3
    sql = build_write_script(ready, [], "202607")
    assert sql.count("INSERT INTO S_PRD") == 3
    assert "CAST(PRD_QT_P AS INTEGER)=3" in sql


def test_batch_page_toggles_duplicate_sum(tmp_path):
    app = create_app(Settings(
        outputs=tmp_path / "outputs", backups=tmp_path / "backups", profile=tmp_path / "profile",
        professionals_file=ROOT / "data" / "profissionais.example.json",
    ))
    service = app.state.services["batch"]
    batch_id, payload = _pec_batch(service)
    path = f"/lote/{batch_id}"
    action = f"{path}/somar-duplicados"

    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        login(client)
        html = client.get(path).text
        assert "Somar duplicados na quantidade (2)" in html
        assert "<th>Qtd.</th>" in html

        response = client.post(action, data={"review_sha256": payload["review_sha256"], "enabled": "1"}, follow_redirects=False)
        assert response.status_code == 303
        html = client.get(path).text
        assert "Voltar a ignorar duplicados" in html and "Soma de duplicados ativa" in html
        assert 'class="quantity-badge">3<' in html
        assert html.count('data-status="SOMADO_NA_QUANTIDADE"') == 2

        stale = client.post(action, data={"review_sha256": payload["review_sha256"], "enabled": "0"})
        assert stale.status_code == 400

        current = service.reviews.read(batch_id, "revisao_planilha.json")
        client.post(action, data={"review_sha256": current["review_sha256"], "enabled": "0"})
        html = client.get(path).text
        assert "Somar duplicados na quantidade (2)" in html
        assert "SOMADO_NA_QUANTIDADE" not in html
