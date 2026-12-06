"""python -m unittest voz.test_estudio (ffmpeg y ffprobe para la prueba de exportación)."""
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from .estudio import EstudioVoz
from .generar import backend, modelo


class VozTests(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.raiz = Path(self.temporal.name)
        self.estudio = EstudioVoz(self.raiz, lambda: False, lambda n: self.raiz / "salidas" / (n + ".mp4"))
        self.estudio.salidas.mkdir(parents=True)

    def tearDown(self):
        self.temporal.cleanup()

    def audio(self, segundos):
        p = self.estudio.salidas / ("a" * 32 + ".wav")
        with wave.open(str(p), "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\0\0" * int(24000 * segundos))
        return p

    def test_plataformas(self):
        for sistema, chip, esperado in [("darwin", "arm64", "mlx"), ("darwin", "x86_64", "torch"),
                                         ("win32", "AMD64", "torch"), ("linux", "aarch64", "torch")]:
            with self.subTest(sistema=sistema, chip=chip), patch("sys.platform", sistema), patch("platform.machine", return_value=chip):
                self.assertEqual(backend(), esperado)
                self.assertEqual(modelo("1.7B").endswith("-bf16"), esperado == "mlx")

    def test_archivo_rechaza_traversal(self):
        self.audio(1)
        self.assertIsNotNone(self.estudio.archivo("a" * 32 + ".wav"))
        for nombre in ("../cola.json", "/etc/passwd", "a" * 32 + ".log"):
            self.assertIsNone(self.estudio.archivo(nombre))

    def test_sin_instalar_error_util(self):
        with self.assertRaisesRegex(ValueError, "instalar.py"):
            self.estudio.crear({"texto": "Hola"})

    def test_fallo_de_deteccion_libera_hardware(self):
        self.estudio.ocupado = lambda: (_ for _ in ()).throw(OSError("no disponible"))
        self.estudio.actual = {"estado": "esperando"}
        self.estudio._generar("a" * 32, "Hola", "Ryan", "", "1.7B")
        self.assertEqual(self.estudio.estado()["trabajo"]["estado"], "error")
        self.assertTrue(self.estudio.hardware.acquire(blocking=False))
        self.estudio.hardware.release()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requiere ffmpeg y ffprobe")
    def test_exportar_preserva_video_y_no_corta_narracion(self):
        p = self.raiz / "salidas" / "escena.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=16:d=2",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)], check=True)
        huella = hashlib.sha256(p.read_bytes()).hexdigest()
        self.audio(1)
        r = self.estudio.unir({"id": "a" * 32, "video": "escena"})
        out = self.estudio.archivo(r["url"].split("/")[-1])
        info = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out)],
                              capture_output=True, text=True, check=True)
        d = json.loads(info.stdout)
        self.assertEqual({s["codec_type"] for s in d["streams"]}, {"video", "audio"})
        self.assertAlmostEqual(float(d["format"]["duration"]), 2, delta=.15)
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), huella)
        self.audio(3)
        with self.assertRaisesRegex(ValueError, "no se recortó"):
            self.estudio.unir({"id": "a" * 32, "video": "escena"})
        self.assertEqual(len(list(self.estudio.salidas.glob("*.mp4"))), 1)
        # La narración también puede aplicarse al montaje de varias escenas.
        export = self.raiz / "salidas" / "export"
        export.mkdir()
        shutil.copyfile(p, export / "linea_20261202-120000-001.mp4")
        self.assertIn("linea_20261202-120000-001", self.estudio.videos())
        self.audio(1)
        r = self.estudio.unir({"id": "a" * 32, "video": "linea_20261202-120000-001"})
        self.assertTrue(self.estudio.archivo(r["url"].split("/")[-1]).is_file())


if __name__ == "__main__":
    unittest.main()
