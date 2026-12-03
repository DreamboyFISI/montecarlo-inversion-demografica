"""Lanzamiento en el cluster de laptops (docs/08_cluster_dos_laptops.md), para la interfaz.

El cluster exige que el proyecto este en la misma ruta en todos los nodos (por ejemplo
/opt/montecarlo-inversion-demografica), que no es la del repositorio de trabajo. Por eso aqui no se
llama a `ejecutar`: se lanza cluster_laptops/ejecutar_laptops.sh de esa copia, que escribe los CSV en
su propio disco, y a la carpeta de salida solo se traen los archivos livianos y el reparto por proceso.
No se genera procedencia.json: su contexto describe un solo equipo y aqui participan varios.
"""

from __future__ import annotations

import csv
import os
import re
import shutil
import subprocess
from pathlib import Path

PROYECTO_CLUSTER = "/opt/montecarlo-inversion-demografica"
# escenarios.csv y factores_escenarios.csv (cientos de MB con 10^7 escenarios) se quedan en el cluster.
LIVIANOS = ("metricas.csv", "distribucion.csv", "distribucion_anio.svg", "config_usada.ini",
            "parametros_efectivos.txt", "resumen.txt", "trayectoria_escenario_1.csv")
COLUMNAS_REPARTO = ("proceso", "equipo", "dispositivo", "escenarios", "porcentaje",
                    "escenarios_por_segundo", "segundos_computo")
_LINEA_REPARTO = re.compile(
    r"^Proceso (\d+) \[(.+?)\] \((.+)\): (\d+) escenarios \(([\d.]+) %\), "
    r"velocidad medida ([\d.]+) esc/s, computo ([\d.]+) s\s*$")
_LINEA_RESULTADOS = re.compile(r"^Resultados en: (.+?)\s*$")


def extraer_reparto(texto: str) -> list[dict[str, str]]:
    """Filas del bloque «--- Reparto ---» que imprime simulador_mpi_cuda."""
    filas = []
    for linea in texto.splitlines():
        m = _LINEA_REPARTO.match(linea.strip())
        if m:
            filas.append(dict(zip(COLUMNAS_REPARTO, m.groups())))
    return filas


def guardar_reparto(carpeta: Path, texto: str) -> bool:
    filas = extraer_reparto(texto)
    if not filas:
        return False
    with (carpeta / "reparto.csv").open("w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=COLUMNAS_REPARTO)
        escritor.writeheader()
        escritor.writerows(filas)
    return True


def leer_reparto(carpeta: Path | str) -> list[dict[str, str]]:
    archivo = Path(carpeta) / "reparto.csv"
    if not archivo.is_file():
        return []
    with archivo.open(newline="", encoding="utf-8-sig") as f:
        return [fila for fila in csv.DictReader(f) if set(COLUMNAS_REPARTO) <= fila.keys()]


def _script(proyecto: Path | str) -> Path:
    script = Path(proyecto) / "MonteCarlo_Paralelo" / "cluster_laptops" / "ejecutar_laptops.sh"
    if not script.is_file():
        raise FileNotFoundError(
            f"No existe {script}. El cluster necesita una copia del proyecto en la misma ruta en todas "
            "las laptops (ver docs/08_cluster_dos_laptops.md).")
    return script


def _lanzar(proyecto: Path | str, argumentos: list[str], hostfile: str | None) -> subprocess.CompletedProcess:
    script = _script(proyecto)
    # Sin zlib, PMIx repite un aviso largo en cada mpirun; es inofensivo y taparia el resultado.
    entorno = dict(os.environ, PMIX_MCA_pcompress_base_silence_warning="1")
    if hostfile:
        entorno["HOSTFILE"] = str(hostfile)
    return subprocess.run(["bash", str(script), *argumentos], cwd=script.parent.parent, env=entorno,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def verificar_cluster(proyecto: Path | str = PROYECTO_CLUSTER, hostfile: str | None = None) -> str:
    """SSH, GPU, binario, datos y OpenMPI de cada nodo, y un mpirun de prueba."""
    p = _lanzar(proyecto, ["verificar"], hostfile)
    if p.returncode != 0:
        texto = (p.stdout + ("\n" + p.stderr if p.stderr.strip() else "")).strip()
        raise RuntimeError(f"El cluster no esta listo:\n{texto}")
    return p.stdout.strip()


def ejecutar_cluster(config: str, salida: Path | str, escenarios: int,
                     proyecto: Path | str = PROYECTO_CLUSTER, hostfile: str | None = None) -> Path:
    """Corre simulador_mpi_cuda en todos los nodos del hostfile y deja en `salida` los archivos livianos."""
    if not 1 <= int(escenarios) <= 1_000_000_000:
        raise ValueError("El simulador admite entre 1 y 10^9 escenarios")
    salida = Path(salida).resolve()
    if salida.exists():
        raise ValueError(f"La salida ya existe: {salida}. Elija una carpeta nueva.")
    nombre = Path(config).name  # el script busca el .ini en MonteCarlo_Secuencial de la copia del cluster
    if not (Path(proyecto) / "MonteCarlo_Secuencial" / nombre).is_file():
        raise FileNotFoundError(f"La copia del cluster no tiene {nombre} en MonteCarlo_Secuencial.")
    p = _lanzar(proyecto, [str(int(escenarios)), nombre], hostfile)
    registro = p.stdout + "\n" + p.stderr
    if p.returncode != 0:
        raise RuntimeError(f"Fallo el cluster (codigo {p.returncode}):\n{(p.stderr.strip() or p.stdout.strip())[-3000:]}")
    origen = None
    for linea in p.stdout.splitlines():
        m = _LINEA_RESULTADOS.match(linea)
        if m:
            origen = Path(m.group(1))
    if origen is None or not (origen / "metricas.csv").is_file():
        raise RuntimeError("El cluster termino sin indicar una carpeta de resultados valida.")
    salida.mkdir(parents=True)
    for archivo in LIVIANOS:
        if (origen / archivo).is_file():
            shutil.copy2(origen / archivo, salida / archivo)
    (salida / "ejecucion.log").write_text(registro, encoding="utf-8")
    (salida / "origen_cluster.txt").write_text(
        f"{origen}\nescenarios.csv y factores_escenarios.csv completos quedan en esa carpeta del nodo principal.\n",
        encoding="utf-8")
    guardar_reparto(salida, p.stdout)
    return salida
