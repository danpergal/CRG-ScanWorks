import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import Manga_Splitter_Web as web  # noqa: E402
from services import perfiles  # noqa: E402


@pytest.fixture(autouse=True)
def _configuracion_de_prueba(tmp_path_factory, monkeypatch):
    """Los perfiles de las pruebas no tocan los del usuario."""
    carpeta = tmp_path_factory.mktemp("config")
    monkeypatch.setattr(perfiles, "ruta_perfiles", lambda: str(carpeta / "CRG ScanWorks" / "perfiles.json"))


@pytest.fixture()
def cliente():
    return TestClient(web.app, base_url="http://127.0.0.1", headers={"X-Splitter": "1"})
