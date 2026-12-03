"""Reparto por proceso del cluster de laptops: lectura de la salida real, sin lanzar nada."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from MonteCarlo_Analisis.cluster import (COLUMNAS_REPARTO, ejecutar_cluster, extraer_reparto,
                                         guardar_reparto, leer_reparto, verificar_cluster)

# Bloque impreso por simulador_mpi_cuda en la corrida de 10^6 escenarios en dos laptops (2026-12-03).
SALIDA = """Media 2054.50, desviacion 2.30 anios, rango 2044-2065; sin inversion: 6459 de 1000000 (0.65 %)
--- Reparto (calibracion, 1.32 s) ---
Proceso 0 [DESKTOP-DJM696P] (GPU NVIDIA GeForce RTX 4050 Laptop GPU): 473756 escenarios (47.38 %), velocidad medida 83683.45 esc/s, computo 5.46 s
Proceso 1 [DESKTOP-DJM696P] (CPU, 15 hilos): 258183 escenarios (25.82 %), velocidad medida 45604.96 esc/s, computo 5.93 s
Proceso 2 [nodo2] (GPU NVIDIA GeForce GTX 1050 Ti): 189497 escenarios (18.95 %), velocidad medida 33472.47 esc/s, computo 5.49 s
Proceso 3 [nodo2] (CPU, 7 hilos): 78564 escenarios (7.86 %), velocidad medida 13877.42 esc/s, computo 5.73 s
Resultados en: /opt/proyecto/MonteCarlo_Paralelo/resultados_laptops/laptops_np4_R1000000
"""


class RepartoCluster(unittest.TestCase):
    def test_extrae_una_fila_por_proceso(self):
        filas = extraer_reparto(SALIDA)
        self.assertEqual([f["proceso"] for f in filas], ["0", "1", "2", "3"])
        self.assertEqual([f["equipo"] for f in filas], ["DESKTOP-DJM696P"] * 2 + ["nodo2"] * 2)
        self.assertEqual(filas[0]["dispositivo"], "GPU NVIDIA GeForce RTX 4050 Laptop GPU")
        self.assertEqual(filas[3]["dispositivo"], "CPU, 7 hilos")
        self.assertEqual(sum(int(f["escenarios"]) for f in filas), 1_000_000)
        self.assertEqual(filas[2]["segundos_computo"], "5.49")

    def test_guardar_y_leer_conservan_las_columnas(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            self.assertTrue(guardar_reparto(carpeta, SALIDA))
            filas = leer_reparto(carpeta)
            self.assertEqual(len(filas), 4)
            self.assertEqual(tuple(filas[0]), COLUMNAS_REPARTO)
            self.assertEqual(filas, extraer_reparto(SALIDA))

    def test_sin_reparto_no_se_crea_archivo(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            self.assertFalse(guardar_reparto(carpeta, "Completado: 10 escenarios.\n"))
            self.assertFalse((carpeta / "reparto.csv").exists())
            self.assertEqual(leer_reparto(carpeta), [])

    def test_sin_copia_del_cluster_se_explica_el_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(FileNotFoundError, "misma ruta"):
                verificar_cluster(Path(tmp) / "no_existe")
            with self.assertRaisesRegex(FileNotFoundError, "config_incertidumbre.ini"):
                ejecutar_cluster("config_incertidumbre.ini", Path(tmp) / "salida", 10, Path(tmp) / "no_existe")
            self.assertFalse((Path(tmp) / "salida").exists())


if __name__ == "__main__":
    unittest.main()
