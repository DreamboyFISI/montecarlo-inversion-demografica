"""Interfaz de escritorio y panel de presentacion para la simulacion Monte Carlo y Clustering.
Proyecto: montecarlo-inversion-demografica (hasta S13)

Uso desde la raiz o desde MonteCarlo_Secuencial:
    python MonteCarlo_Secuencial/interfaz.py

Permite presentar:
1. Simulacion Monte Carlo: secuencial, OpenMP, MPI, Hibrido (S11), Go, CUDA y MPI + CUDA,
   con muestreo estandar o rapido.
2. Segmentacion y Mineria de Datos (Clustering S11-S12): perfiles demograficos,
   graficos de dispersion de factores, boxplots de anio de cruce, arbol de decision
   explicable y agrupamiento de edades simples (Parte B).
3. Analisis S13 por ejecucion, campanas comparables y exportacion de informes.
4. Arquitectura Scrum.
"""

from __future__ import annotations

import csv
import math
import os
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import matplotlib.image as mpimg

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
GO_BASE = ROOT / "MonteCarlo_Go"
CLUSTERING_BASE = ROOT / "MonteCarlo_Clustering"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from MonteCarlo_Analisis.cluster import PROYECTO_CLUSTER, leer_reparto
from MonteCarlo_Analisis.panel import PanelAnalisis
from MonteCarlo_Analisis.procedencia import ruta_visible
from MonteCarlo_Analisis.resultados import analizar_ejecucion

# Paleta cromatica moderna y profesional
AZUL = "#1E5F8A"
AZUL_OSCURO = "#133C57"
CELESTE = "#0288D1"
MENTA = "#26A69A"
VERDE = "#43A047"
FONDO = "#F5F7FA"
TEXTO = "#1C2D42"
GRIS = "#546E7A"
BLANCO = "#FFFFFF"
NARANJA = "#FB8C00"
ROJO = "#E53935"

# Motor que reparte los escenarios entre las laptops del hostfile (docs/08_cluster_dos_laptops.md).
MOTOR_CLUSTER = "C++ MPI + CUDA + OpenMP (2 laptops)"


def entero_positivo(texto: str) -> int:
    valor = int(texto.replace(" ", "").replace(",", ""))
    if valor < 1 or valor > 1_000_000_000:
        raise ValueError
    return valor


def duracion_legible(segundos: float) -> str:
    if segundos < 60:
        return f"{segundos:.2f} s"
    if segundos < 3600:
        return f"{segundos / 60:.1f} min"
    return f"{segundos / 3600:.1f} h"


def ruta_a_wsl(p: Path) -> str:
    res = p.resolve().as_posix()
    if len(res) >= 2 and res[1] == ':':
        return f"/mnt/{res[0].lower()}{res[2:]}"
    return res


# wsl.exe escribe sus propios mensajes en UTF-16; con WSL_UTF8=1 los entrega en UTF-8. Sin esto, un
# error de WSL se leia como "N" (la primera letra seguida de un byte nulo).
ENTORNO_WSL = dict(os.environ, WSL_UTF8="1")


def explicar_error_wsl(detalle: str, comando: list[str]) -> str:
    """Limpia el mensaje y, si el fallo es de WSL y no del simulador, dice que hacer."""
    detalle = detalle.replace("\x00", "").strip()
    if comando and comando[0] == "wsl":
        distro = comando[2] if len(comando) > 2 else "Ubuntu"
        if "WSL_E_DISTRO_NOT_FOUND" in detalle:
            return (f"No existe la distribución WSL «{distro}» en este equipo.\n\n"
                    "Los motores OpenMP, MPI, híbrido, CUDA y MPI + CUDA se ejecutan dentro de WSL. "
                    f"Instálela con:  wsl --install -d {distro}\n"
                    "y compile ahí los ejecutables (ver README, «Interfaz gráfica»).\n\n"
                    "Distribuciones disponibles:  wsl -l -v")
        if "python3" in detalle and ("not found" in detalle or "No such file" in detalle):
            return f"Falta python3 en la distribución WSL «{distro}».\n\n{detalle}"
    return detalle


class InterfazMonteCarlo(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Inversión Demográfica del Perú — Monte Carlo, Paralelismo y Análisis S13")
        self.geometry("1280x830")
        self.minsize(1100, 720)
        self.configure(bg=FONDO)

        self.resultados: list[dict[str, str]] = []
        self.intervalos: list[tuple[int, int, int, float]] = []
        self.carpeta_actual: Path | None = None
        self.version_actual = ""
        self.escenarios_actual = 0
        self.proceso: subprocess.Popen[str] | None = None
        self.cola: queue.Queue[tuple[str, object]] = queue.Queue()
        self.trabajo_activo = False
        self.distro_var = tk.StringVar(value="Ubuntu")

        self._configurar_estilos()
        self._construir_interfaz()

        self.after(120, self._procesar_cola)
        # Carga automatica inicial si existen resultados
        ejemplo = BASE / "resultados_incertidumbre"
        if ejemplo.exists():
            self.after(200, lambda: self.cargar_resultados(ejemplo) if self.carpeta_actual is None else None)
        self.after(350, self._cargar_datos_clustering)

    def _configurar_estilos(self) -> None:
        estilo = ttk.Style(self)
        estilo.theme_use("clam")
        estilo.configure("TFrame", background=FONDO)
        estilo.configure("Card.TFrame", background=BLANCO, relief="flat")
        estilo.configure("TLabel", background=FONDO, foreground=TEXTO, font=("Segoe UI", 10))
        estilo.configure("Title.TLabel", font=("Segoe UI Semibold", 18), foreground=AZUL_OSCURO)
        estilo.configure("Subtitle.TLabel", font=("Segoe UI", 9), foreground=GRIS)
        estilo.configure("CardTitle.TLabel", background=BLANCO, font=("Segoe UI Semibold", 9), foreground=GRIS)
        estilo.configure("CardValue.TLabel", background=BLANCO, font=("Segoe UI Semibold", 15), foreground=AZUL)
        estilo.configure("Accent.TButton", background=AZUL, foreground=BLANCO, font=("Segoe UI Semibold", 10), padding=8)
        estilo.map("Accent.TButton", background=[("active", CELESTE), ("disabled", "#B0BEC5")])
        estilo.configure("Soft.TButton", background=MENTA, foreground=BLANCO, font=("Segoe UI Semibold", 9), padding=7)
        estilo.map("Soft.TButton", background=[("active", VERDE)])
        estilo.configure("Card.TCheckbutton", background=BLANCO, foreground=TEXTO, font=("Segoe UI", 9))
        estilo.map("Card.TCheckbutton", background=[("active", BLANCO)])
        estilo.configure("TNotebook", background=FONDO, borderwidth=0)
        estilo.configure("TNotebook.Tab", font=("Segoe UI Semibold", 10), padding=(16, 7), background="#CFD8DC", foreground=TEXTO)
        estilo.map("TNotebook.Tab", background=[("selected", BLANCO), ("active", "#B0BEC5")], foreground=[("selected", AZUL)])
        estilo.configure("Treeview", rowheight=26, background=BLANCO, fieldbackground=BLANCO, font=("Segoe UI", 9))
        estilo.configure("Treeview.Heading", font=("Segoe UI Semibold", 9), background="#ECEFF1", foreground=TEXTO)

    def _construir_interfaz(self) -> None:
        cabecera = tk.Frame(self, bg=BLANCO, height=72, padx=22, pady=10)
        cabecera.pack(fill="x")
        
        info_frame = tk.Frame(cabecera, bg=BLANCO)
        info_frame.pack(side="left")
        tk.Label(
            info_frame,
            text="Inversión Demográfica del Perú — Simulación Monte Carlo y Minería de Datos",
            font=("Segoe UI Semibold", 16),
            bg=BLANCO,
            fg=AZUL_OSCURO
        ).pack(anchor="w")
        tk.Label(
            info_frame,
            text="Programación Paralela y Concurrente · C++17 (Secuencial, OpenMP, MPI, Híbrido S11) + Clustering de Escenarios (S11–S12)",
            font=("Segoe UI", 9),
            bg=BLANCO,
            fg=GRIS
        ).pack(anchor="w")

        badge_frame = tk.Frame(cabecera, bg=BLANCO)
        badge_frame.pack(side="right", padx=10)
        tk.Label(
            badge_frame,
            text="SIMULACIÓN DEMOGRÁFICA",
            bg="#FFF3E0",
            fg="#E65100",
            font=("Segoe UI Semibold", 9),
            padx=10,
            pady=4,
            relief="solid",
            bd=1
        ).pack(anchor="e")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=15, pady=(10, 15))

        # Pestaña 1: Simulacion Monte Carlo
        self.tab_simulacion = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_simulacion, text="  1. Simulación Monte Carlo (S7–S11)  ")
        self._construir_tab_simulacion(self.tab_simulacion)

        # Pestaña 2: Mineria de Datos & Clustering (Semanas 11-12)
        self.tab_clustering = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_clustering, text="  2. Clustering de referencia (S11–S12)  ")
        self._construir_tab_clustering(self.tab_clustering)

        # Pestaña 3: Resumen Ejecutivo & Cronograma Scrum
        self.tab_scrum = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_scrum, text="  3. Arquitectura y Cronograma Scrum  ")
        self._construir_tab_scrum(self.tab_scrum)

        self.panel_analisis = PanelAnalisis(self.notebook, self.seleccionar_resultados,
                                           self._lanzar_campana, self.config_var, self.distro_var)
        self.notebook.add(self.panel_analisis, text="  4. Análisis S13  ")

    # =========================================================================
    # PESTAÑA 1: SIMULACION MONTE CARLO
    # =========================================================================
    def _construir_tab_simulacion(self, padre: ttk.Frame) -> None:
        cuerpo = ttk.Panedwindow(padre, orient="horizontal")
        cuerpo.pack(fill="both", expand=True, padx=10, pady=10)

        lateral = ttk.Frame(cuerpo, style="Card.TFrame", padding=15, width=280)
        principal = ttk.Frame(cuerpo, style="Card.TFrame", padding=12)
        cuerpo.add(lateral, weight=0)
        cuerpo.add(principal, weight=1)

        # Controles
        ttk.Label(lateral, text="PARÁMETROS DE SIMULACIÓN", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 10))

        ttk.Label(lateral, text="Motor / Versión:", background=BLANCO).pack(anchor="w")
        self.motor_var = tk.StringVar(value="C++ Secuencial")
        motores = ["C++ Secuencial", "C++ OpenMP", "C++ MPI", "C++ Híbrido (MPI+OpenMP)", "Go",
                   "C++ CUDA (GPU)", "C++ MPI + CUDA + OpenMP", MOTOR_CLUSTER]
        selector_motor = ttk.Combobox(lateral, textvariable=self.motor_var, values=motores, state="readonly")
        selector_motor.pack(fill="x", pady=(3, 10))
        selector_motor.bind("<<ComboboxSelected>>", lambda _e: self._actualizar_estimacion())

        recursos = ttk.Frame(lateral, style="Card.TFrame")
        recursos.pack(fill="x", pady=(0, 6))
        self.procesos_var = tk.StringVar(value="2")
        self.hilos_var = tk.StringVar(value="2")
        ttk.Label(recursos, text="Procesos MPI:", background=BLANCO).pack(side="left")
        self.procesos_spin = ttk.Spinbox(recursos, from_=1, to=4096, width=4, textvariable=self.procesos_var)
        self.procesos_spin.pack(side="left")
        ttk.Label(recursos, text=" Hilos:", background=BLANCO).pack(side="left")
        self.hilos_spin = ttk.Spinbox(recursos, from_=1, to=4096, width=4, textvariable=self.hilos_var)
        self.hilos_spin.pack(side="left")

        # Cluster de laptops: con ese motor, esta fila sustituye a la de procesos e hilos, que los fijan
        # el hostfile y cada nodo. La ruta es la del proyecto dentro de WSL, la misma en todas las laptops.
        self.recursos = recursos
        self.cluster_var = tk.StringVar(value=PROYECTO_CLUSTER)
        self.cluster_frame = ttk.Frame(lateral, style="Card.TFrame")
        ttk.Label(self.cluster_frame, text="Ruta WSL:", background=BLANCO).pack(side="left")
        self.verificar_btn = ttk.Button(self.cluster_frame, text="Verificar", width=9, command=self.verificar_cluster)
        self.verificar_btn.pack(side="right", padx=(4, 0))
        ttk.Entry(self.cluster_frame, textvariable=self.cluster_var).pack(side="left", fill="x", expand=True)

        # Muestreo rapido: binomial por inversion/BTRS y corte en la primera inversion. Solo C++; las
        # versiones con GPU lo usan siempre.
        self.rapido_var = tk.BooleanVar(value=False)
        self._rapido_elegido: bool | None = None
        self.rapido_chk = ttk.Checkbutton(lateral, text="Muestreo rápido (equivalente, no idéntico)",
                                          variable=self.rapido_var, style="Card.TCheckbutton",
                                          command=self._actualizar_estimacion)
        self.rapido_chk.pack(anchor="w", pady=(0, 8))

        ttk.Label(lateral, text="Configuración (.ini):", background=BLANCO).pack(anchor="w")
        self.config_var = tk.StringVar(value="config_incertidumbre.ini")
        opciones_ini = [p.name for p in BASE.glob("config*.ini")]
        if not opciones_ini:
            opciones_ini = ["config_incertidumbre.ini", "config_demostracion.ini"]
        ttk.Combobox(lateral, textvariable=self.config_var, values=opciones_ini, state="readonly").pack(fill="x", pady=(3, 10))

        ttk.Label(lateral, text="Cantidad de escenarios:", background=BLANCO).pack(anchor="w")
        self.escenarios_var = tk.StringVar(value="10000")
        entrada_esc = ttk.Entry(lateral, textvariable=self.escenarios_var)
        entrada_esc.pack(fill="x", pady=(3, 6))
        entrada_esc.bind("<KeyRelease>", lambda _e: self._actualizar_estimacion())

        rapidos = ttk.Frame(lateral, style="Card.TFrame")
        rapidos.pack(fill="x", pady=(0, 8))
        for val, lbl in ((1_000, "1k"), (10_000, "10k"), (100_000, "100k"), (1_000_000, "1M")):
            ttk.Button(rapidos, text=lbl, width=4, command=lambda v=val: self._poner_escenarios(v)).pack(side="left", padx=(0, 2))

        self.aviso_var = tk.StringVar()
        self.aviso = tk.Label(lateral, textvariable=self.aviso_var, bg=BLANCO, fg=GRIS, justify="left", wraplength=240, font=("Segoe UI", 8))
        self.aviso.pack(fill="x", pady=(0, 8))
        self._actualizar_estimacion()

        self.ejecutar_btn = ttk.Button(lateral, text="▶ Ejecutar Simulación", style="Accent.TButton", command=self.ejecutar)
        self.ejecutar_btn.pack(fill="x", pady=(2, 6))

        ttk.Button(lateral, text="📁 Seleccionar Carpeta CSV...", style="Soft.TButton", command=self.seleccionar_resultados).pack(fill="x", pady=(0, 4))

        precargas = ttk.Frame(lateral, style="Card.TFrame")
        precargas.pack(fill="x", pady=(0, 4))
        ttk.Button(precargas, text="📊 Cargar 10k", width=11, command=lambda: self._cargar_preset("resultados_incertidumbre")).pack(side="left", padx=(0, 4))
        ttk.Button(precargas, text="⚡ Cargar 1M (S12)", width=15, command=lambda: self._cargar_preset("resultados_1000000")).pack(side="left")

        self.progreso = ttk.Progressbar(lateral, mode="indeterminate")
        self.progreso.pack(fill="x", pady=(14, 4))
        self.estado_var = tk.StringVar(value="Listo")
        tk.Label(lateral, textvariable=self.estado_var, bg=BLANCO, fg=GRIS, justify="left", wraplength=240, font=("Segoe UI", 8)).pack(fill="x")

        ttk.Separator(lateral).pack(fill="x", pady=12)
        ttk.Label(lateral, text="HIPÓTESIS DEMOGRÁFICA", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 4))
        tk.Label(
            lateral,
            text="Inversión: primer año donde A (≥65 años) > J (<15 años); el empate no cuenta. "
                 "El resultado depende de los datos y de la configuración seleccionada. "
                 "El análisis S13 se actualiza al terminar o cargar una ejecución.",
            bg=BLANCO, fg=GRIS, justify="left", wraplength=240, font=("Segoe UI", 8)
        ).pack(fill="x")

        # Grafico y metricas
        barra_g = ttk.Frame(principal, style="Card.TFrame")
        barra_g.pack(fill="x")
        ttk.Label(barra_g, text="DISTRIBUCIÓN DEL AÑO DE INVERSIÓN DEMOGRÁFICA", style="CardTitle.TLabel").pack(side="left")
        self.vista_var = tk.StringVar(value="Probabilidad anual")
        selector_vista = ttk.Combobox(barra_g, textvariable=self.vista_var, values=["Probabilidad anual", "Probabilidad acumulada"], state="readonly", width=22)
        selector_vista.pack(side="right")
        selector_vista.bind("<<ComboboxSelected>>", lambda _e: self.dibujar())

        self.figura = Figure(figsize=(7.5, 3.8), dpi=100, facecolor=BLANCO)
        self.eje = self.figura.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.figura, master=principal)
        # Altura pedida baja: el grafico ocupa el espacio que sobre y cede sitio a la tabla de reparto.
        self.canvas.get_tk_widget().configure(height=230)
        self.canvas.get_tk_widget().pack(fill="both", expand=True, pady=(6, 0))
        self.canvas.mpl_connect("motion_notify_event", self._mostrar_punto)
        self.anotacion = None
        self.dibujar()

        self.resumen_var = tk.StringVar(value="Cargando resultados...")
        tk.Label(principal, textvariable=self.resumen_var, bg="#E8F5E9", fg=TEXTO, anchor="w", padx=10, pady=6, font=("Segoe UI Semibold", 9)).pack(fill="x", pady=(4, 0))
        self.intervalos_var = tk.StringVar(value="")
        tk.Label(principal, textvariable=self.intervalos_var, bg="#E1F5FE", fg=TEXTO, anchor="w", padx=10, pady=5, font=("Segoe UI", 8)).pack(fill="x", pady=(2, 6))

        # Tarjetas de metricas inferiores
        tarjetas = ttk.Frame(principal, padding=(0, 0, 0, 6))
        tarjetas.pack(fill="x")
        nombres = ["Escenarios", "Tiempo total", "ms / escenario", "Rendimiento", "CPU / pared", "RSS pico"]
        self.metricas_vars: dict[str, tk.StringVar] = {}
        for i, nombre in enumerate(nombres):
            tarjeta = ttk.Frame(tarjetas, style="Card.TFrame", padding=(10, 6))
            tarjeta.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 5, 0))
            tarjetas.columnconfigure(i, weight=1)
            ttk.Label(tarjeta, text=nombre, style="CardTitle.TLabel").pack(anchor="w")
            var = tk.StringVar(value="--")
            ttk.Label(tarjeta, textvariable=var, style="CardValue.TLabel").pack(anchor="w", pady=(1, 0))
            self.metricas_vars[nombre] = var

        # Reparto por proceso de MPI + CUDA (una fila por GPU o CPU de cada equipo). Solo aparece
        # cuando la ejecucion cargada trae reparto.csv.
        self.reparto_frame = ttk.Frame(principal, style="Card.TFrame")
        self.reparto_titulo = tk.StringVar(value="REPARTO DEL TRABAJO ENTRE PROCESOS")
        ttk.Label(self.reparto_frame, textvariable=self.reparto_titulo, style="CardTitle.TLabel").pack(anchor="w", pady=(0, 4))
        columnas_r = ("proceso", "equipo", "dispositivo", "escenarios", "porcentaje", "velocidad", "computo")
        self.tree_reparto = ttk.Treeview(self.reparto_frame, columns=columnas_r, show="headings", height=4)
        for col, texto, ancho, ancla in (
                ("proceso", "Proceso", 60, "center"), ("equipo", "Equipo (nodo)", 150, "w"),
                ("dispositivo", "Dispositivo", 270, "w"), ("escenarios", "Escenarios", 100, "e"),
                ("porcentaje", "% del total", 80, "e"), ("velocidad", "Velocidad (esc/s)", 115, "e"),
                ("computo", "Cómputo (s)", 85, "e")):
            self.tree_reparto.heading(col, text=texto)
            self.tree_reparto.column(col, width=ancho, anchor=ancla)
        self.tree_reparto.pack(fill="x")

    # =========================================================================
    # PESTAÑA 2: CLUSTERING Y REGÍMENES DEMOGRÁFICOS (S11-S12)
    # =========================================================================
    def _construir_tab_clustering(self, padre: ttk.Frame) -> None:
        cuerpo = ttk.Panedwindow(padre, orient="horizontal")
        cuerpo.pack(fill="both", expand=True, padx=10, pady=10)

        panel_control = ttk.Frame(cuerpo, style="Card.TFrame", padding=14, width=320)
        panel_visual = ttk.Frame(cuerpo, style="Card.TFrame", padding=12)
        cuerpo.add(panel_control, weight=0)
        cuerpo.add(panel_visual, weight=1)

        ttk.Label(panel_control, text="VISOR DE MINERÍA DE DATOS", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 8))
        ttk.Label(panel_control,
                  text="Referencia S11–S12: resultados_incertidumbre (10 000 escenarios). "
                       "Los indicadores y perfiles documentados aquí no pertenecen automáticamente "
                       "a la ejecución seleccionada. Su análisis actual está en la pestaña S13.",
                  wraplength=270, background=BLANCO).pack(fill="x", pady=(0, 8))
        ttk.Label(panel_control, text="Seleccionar lámina explicativa:", background=BLANCO).pack(anchor="w")

        self.grafico_clustering_var = tk.StringVar(value="04. Espacio de Factores por Régimen")
        self.mapa_graficos = {
            "04. Espacio de Factores por Régimen": CLUSTERING_BASE / "graficos_clustering" / "04_scatter_factores_clusters.png",
            "05. Distribución de Años por Segmento (Boxplots)": CLUSTERING_BASE / "graficos_clustering" / "05_distribucion_anio_clusters.png",
            "08. Árbol de Decisión Explicable (Surrogate Tree)": CLUSTERING_BASE / "graficos_clustering" / "08_arbol_decision_reglas.png",
            "06. Proyección PCA 2D (99.4% Varianza)": CLUSTERING_BASE / "graficos_clustering" / "06_scatter_pca.png",
            "07. Comparativa de Algoritmos (Silhouette, DB, CH)": CLUSTERING_BASE / "graficos_clustering" / "07_comparativa_metricas_algoritmos.png",
            "01. Método del Codo y Silhouette (K-Means)": CLUSTERING_BASE / "graficos_clustering" / "01_codo_silhouette_kmeans.png",
            "02. Dendrograma Truncado de Enlace Ward": CLUSTERING_BASE / "graficos_clustering" / "02_dendrograma_jerarquico.png",
            "03. Curva de k-distancias DBSCAN (eps=0.145)": CLUSTERING_BASE / "graficos_clustering" / "03_k_distancias_dbscan.png",
            "Parte B: Perfiles de Edades vs Cortes Oficiales": CLUSTERING_BASE / "graficos_edades" / "03_clusters_edades_vs_oficial.png",
            "Parte B: Perfiles de Mortalidad y Fecundidad": CLUSTERING_BASE / "graficos_edades" / "01_perfiles_demograficos_edad.png",
        }

        combo_lamina = ttk.Combobox(panel_control, textvariable=self.grafico_clustering_var, values=list(self.mapa_graficos.keys()), state="readonly")
        combo_lamina.pack(fill="x", pady=(3, 12))
        combo_lamina.bind("<<ComboboxSelected>>", lambda _e: self._dibujar_grafico_clustering())

        ttk.Button(panel_control, text="🔄 Recalcular Clustering (Python)", style="Soft.TButton", command=self._ejecutar_clustering_script).pack(fill="x", pady=(0, 10))

        ttk.Separator(panel_control).pack(fill="x", pady=8)
        ttk.Label(panel_control, text="MÉTRICAS CLAVE (K-MEANS k=3)", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 4))

        self.kpis_clustering = {
            "Silhouette Score": "0.3165 (Modesta honesta)",
            "Davies-Bouldin": "1.0312",
            "Calinski-Harabasz": "6 203.1",
            "Exactitud Árbol": "89.51 %",
            "Estabilidad ARI": "0.9352 ± 0.038",
            "Speedup 1 vs multi": "1.26x (OpenMP/BLAS)"
        }
        for k, v in self.kpis_clustering.items():
            f = tk.Frame(panel_control, bg=BLANCO)
            f.pack(fill="x", pady=2)
            tk.Label(f, text=f"{k}:", font=("Segoe UI Semibold", 8), bg=BLANCO, fg=GRIS).pack(side="left")
            tk.Label(f, text=v, font=("Segoe UI Semibold", 8), bg=BLANCO, fg=AZUL).pack(side="right")

        ttk.Separator(panel_control).pack(fill="x", pady=10)
        ttk.Label(panel_control, text="HALLAZGO CENTRAL", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 4))
        tk.Label(
            panel_control,
            text="Fecundidad domina fuertemente (r = +0.97). Fecundidad ≤ 1.01 anticipa la inversión (2046–2054). "
                 "Fecundidad > 1.01 la posterga (2055–2065). En la referencia, fecundidad extrema "
                 "(+13.9%) no cruza dentro del horizonte (0.75%).",
            bg=BLANCO, fg=TEXTO, justify="left", wraplength=250, font=("Segoe UI", 8)
        ).pack(fill="x")

        # Panel visual: Canvas para la lamina y tabla de segmentos abajo
        self.figura_cl = Figure(figsize=(8, 4.4), dpi=100, facecolor=BLANCO)
        self.eje_cl = self.figura_cl.add_subplot(111)
        self.canvas_cl = FigureCanvasTkAgg(self.figura_cl, master=panel_visual)
        self.canvas_cl.get_tk_widget().pack(fill="both", expand=True)

        # Tabla inferior de perfiles demograficos
        ttk.Label(panel_visual, text="PERFILES DEMOGRÁFICOS DE LOS CUATRO REGÍMENES HALLADOS", style="CardTitle.TLabel").pack(anchor="w", pady=(8, 4))
        columnas = ("segmento", "casos", "pct", "anio_medio", "fecundidad", "mortalidad", "dinamica")
        self.tree_perfiles = ttk.Treeview(panel_visual, columns=columnas, show="headings", height=4)
        self.tree_perfiles.heading("segmento", text="Régimen Demográfico")
        self.tree_perfiles.heading("casos", text="Escenarios (N)")
        self.tree_perfiles.heading("pct", text="% Total")
        self.tree_perfiles.heading("anio_medio", text="Año Medio")
        self.tree_perfiles.heading("fecundidad", text="Factor Fecundidad")
        self.tree_perfiles.heading("mortalidad", text="Factor Mortalidad")
        self.tree_perfiles.heading("dinamica", text="Impacto Demográfico en A y J")

        self.tree_perfiles.column("segmento", width=140, anchor="w")
        self.tree_perfiles.column("casos", width=85, anchor="center")
        self.tree_perfiles.column("pct", width=65, anchor="center")
        self.tree_perfiles.column("anio_medio", width=85, anchor="center")
        self.tree_perfiles.column("fecundidad", width=105, anchor="center")
        self.tree_perfiles.column("mortalidad", width=105, anchor="center")
        self.tree_perfiles.column("dinamica", width=250, anchor="w")
        self.tree_perfiles.pack(fill="x")

        self._llenar_tabla_perfiles()
        self._dibujar_grafico_clustering()

    def _llenar_tabla_perfiles(self) -> None:
        self.tree_perfiles.delete(*self.tree_perfiles.get_children())
        datos = [
            ("Inversión Temprana", "3 499", "34.99 %", "2052.5 (min 2046)", "0.9577 ± 0.034", "0.9911 ± 0.011", "Fecundidad baja reduce J; cruce acelerado"),
            ("Inversión Central", "2 958", "29.58 %", "2054.2 (nominal)", "0.9898 ± 0.028", "1.0138 ± 0.010", "Estabilidad en torno a 2054; mortalidad amortigua A"),
            ("Inversión Tardía", "3 468", "34.68 %", "2056.8 (max 2065)", "1.0493 ± 0.026", "0.9967 ± 0.013", "Fecundidad alta expande J; inversión postergada"),
            ("Sin Inversión", "75", "0.75 %", "> 2065 (Censurado)", "1.1389 ± 0.016", "1.0057 ± 0.016", "Referencia: sin cruce en el horizonte"),
        ]
        for fila in datos:
            self.tree_perfiles.insert("", "end", values=fila)

    def _dibujar_grafico_clustering(self) -> None:
        self.eje_cl.clear()
        nombre = self.grafico_clustering_var.get()
        ruta = self.mapa_graficos.get(nombre)

        if ruta and ruta.exists():
            try:
                img = mpimg.imread(str(ruta))
                self.eje_cl.imshow(img)
                self.eje_cl.axis("off")
                self.figura_cl.tight_layout()
                self.canvas_cl.draw_idle()
                return
            except Exception as e:
                print("Error cargando imagen:", e)

        self.eje_cl.text(0.5, 0.5, f"Lámina no encontrada:\n{ruta}\nEjecute el script de clustering para generarla.",
                         ha="center", va="center", color=ROJO, fontsize=11, transform=self.eje_cl.transAxes)
        self.eje_cl.axis("off")
        self.canvas_cl.draw_idle()

    def _cargar_datos_clustering(self) -> None:
        self._dibujar_grafico_clustering()

    def _ejecutar_clustering_script(self) -> None:
        script = CLUSTERING_BASE / "scripts" / "clustering_escenarios.py"
        entrada = BASE / "resultados_incertidumbre"
        salida_tmp = CLUSTERING_BASE / f"resultados_clustering_{datetime.now().strftime('%H%M%S')}"
        if not script.exists() or not entrada.exists():
            messagebox.showerror("Error", f"No se encontró el script o la entrada en {script}")
            return
        cmd = [sys.executable, str(script), str(entrada), str(salida_tmp), "--carpeta-graficos", str(CLUSTERING_BASE / "graficos_clustering")]
        try:
            messagebox.showinfo("Clustering", "Ejecutando clustering de escenarios en segundo plano...")
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if res.returncode == 0:
                messagebox.showinfo("Clustering completado", "Clustering recalculado exitosamente.")
                self._dibujar_grafico_clustering()
            else:
                messagebox.showerror("Fallo en clustering", res.stderr or res.stdout)
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    # =========================================================================
    # PESTAÑA 3: RESUMEN Y CRONOGRAMA SCRUM
    # =========================================================================
    def _construir_tab_scrum(self, padre: ttk.Frame) -> None:
        lienzo_s = tk.Canvas(padre, bg=FONDO, highlightthickness=0)
        scroll_s = ttk.Scrollbar(padre, orient="vertical", command=lienzo_s.yview)
        lienzo_s.configure(yscrollcommand=scroll_s.set)
        scroll_s.pack(side="right", fill="y")
        lienzo_s.pack(side="left", fill="both", expand=True)

        cont = ttk.Frame(lienzo_s, padding=16)
        ventana_s = lienzo_s.create_window((0, 0), window=cont, anchor="nw")
        cont.bind("<Configure>", lambda _e: lienzo_s.configure(scrollregion=lienzo_s.bbox("all")))
        lienzo_s.bind("<Configure>", lambda e: lienzo_s.itemconfigure(ventana_s, width=e.width))


        # Tarjeta de Cronograma Scrum
        t_scrum = ttk.Frame(cont, style="Card.TFrame", padding=14)
        t_scrum.pack(fill="x", pady=(0, 12))
        ttk.Label(t_scrum, text="CRONOGRAMA SCRUM DEL PROYECTO (SEMANAS 4 A 15)", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 8))

        columnas_s = ("sprint", "semana", "actividad", "estado")
        tree_s = ttk.Treeview(t_scrum, columns=columnas_s, show="headings", height=10)
        tree_s.heading("sprint", text="Sprint")
        tree_s.heading("semana", text="Semana")
        tree_s.heading("actividad", text="Actividad / Entregable")
        tree_s.heading("estado", text="Estado en Repositorio")

        tree_s.column("sprint", width=90, anchor="center")
        tree_s.column("semana", width=80, anchor="center")
        tree_s.column("actividad", width=480, anchor="w")
        tree_s.column("estado", width=160, anchor="center")
        tree_s.pack(fill="x")

        actividades_scrum = [
            ("Sprint 1", "S4", "Definición del Product Backlog (PB-01) y Criterios de Aceptación", "✔ Hecho"),
            ("Sprint 1", "S4–S5", "Recopilación y limpieza de datos (28 pruebas, edades simples)", "✔ Hecho"),
            ("Sprint 1", "S5–S6", "Diseño del modelo probabilístico (Poisson, binomiales, semillas)", "✔ Hecho"),
            ("Sprint 2", "S7", "Implementación secuencial en C++17 (simulador, 12 pruebas controladas)", "✔ Hecho"),
            ("Sprint 2", "S8", "Pausa académica por exámenes parciales", "— Pausa"),
            ("Sprint 2", "S9", "Validación estadística y línea base T1 (R=10³, 10⁴, 10⁵)", "✔ Hecho"),
            ("Sprint 3", "S10", "Paralelización con OpenMP (simulador_omp) y MPI + Docker (simulador_mpi)", "✔ Hecho"),
            ("Sprint 3", "S11", "Integración híbrida MPI + OpenMP (simulador_hibrido, PB-08)", "✔ Implementado"),
            ("Extra", "S13", "Muestreo rápido y versiones CUDA y MPI + CUDA + OpenMP (10 M de escenarios en 2,1 min)", "✔ Implementado"),
            ("Sprint 3", "S11–S12", "Modelamiento Avanzado: Clustering de Escenarios y Edades (docs/06)", "✔ Implementado"),
            ("Sprint 3", "S12", "Ejecución masiva de 10 millones de escenarios (R = 10⁷, híbrido 4 × 2)", "✔ Ejecutado y Disponible"),
            ("Sprint 4", "S13", "Análisis dinámico, campañas comparables y exportación (PB-10)", "✔ Implementado; medir en equipo final"),
            ("Sprint 4", "S14", "Informe final, correcciones y ensayo de diapositivas", "⏳ En preparación"),
            ("Cierre", "S15", "Presentación final del proyecto", "📅 Programado"),
        ]
        for a in actividades_scrum:
            tree_s.insert("", "end", values=a)

        # Tarjeta de Arquitectura Hibrida S11
        t_s11 = ttk.Frame(cont, style="Card.TFrame", padding=14)
        t_s11.pack(fill="x")
        ttk.Label(t_s11, text="INTEGRACIÓN HÍBRIDA MPI + OPENMP (SEMANA 11)", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))
        tk.Label(
            t_s11,
            text="• Proceso multinodo con MPI: divide los R escenarios en P bloques contiguos balanceados.\n"
                 "• Multihilo multinúcleo con OpenMP: cada proceso crea H hilos con schedule(dynamic, 16) para computar su bloque.\n"
                 "• Inicialización segura: MPI_Init_thread con MPI_THREAD_FUNNELED (solo el hilo maestro efectúa llamadas MPI).\n"
                 "• Reunión sin bloqueo: MPI_Gatherv colecta los resultados y el proceso raíz escribe en orden r=0..R-1.\n"
                 "• Reproducibilidad matemática: idéntico byte a byte al secuencial para cualquier P × H con la misma semilla.",
            bg=BLANCO, fg=TEXTO, justify="left", font=("Segoe UI", 9)
        ).pack(anchor="w")

    # =========================================================================
    # LOGICA DE SIMULACION Y GRAFICADO
    # =========================================================================
    def _poner_escenarios(self, valor: int) -> None:
        self.escenarios_var.set(str(valor))
        self._actualizar_estimacion()

    def _cargar_preset(self, subcarpeta: str) -> None:
        p = BASE / subcarpeta
        if not p.exists() or not (p / "distribucion.csv").exists():
            messagebox.showinfo("Preset en proceso", f"La carpeta '{subcarpeta}' aún se está generando o no contiene resultados completos.")
            return
        self.cargar_resultados(p)
        self.estado_var.set(f"Cargado exitosamente preset: {subcarpeta}")

    def _actualizar_estimacion(self) -> None:
        try:
            n = entero_positivo(self.escenarios_var.get())
        except ValueError:
            self.aviso_var.set("Ingrese un entero entre 1 y 1 000 000 000.")
            self.aviso.configure(fg=ROJO)
            return
        motor = self.motor_var.get()
        gpu = "CUDA" in motor
        cluster = motor == MOTOR_CLUSTER
        if hasattr(self, "cluster_frame"):
            if cluster:
                self.recursos.pack_forget()
                self.cluster_frame.pack(fill="x", pady=(0, 6), before=self.rapido_chk)
            else:
                self.cluster_frame.pack_forget()
                self.recursos.pack(fill="x", pady=(0, 6), before=self.rapido_chk)
        # Las versiones con GPU solo existen con muestreo rapido; Go solo con el estandar.
        if hasattr(self, "rapido_chk"):
            forzado = gpu or motor == "Go"
            # Al pasar por un motor que fija el muestreo se recuerda la eleccion del usuario y se
            # restaura al volver a un motor que permite elegir.
            if forzado and self._rapido_elegido is None:
                self._rapido_elegido = self.rapido_var.get()
            if forzado:
                self.rapido_var.set(gpu)
            elif self._rapido_elegido is not None:
                self.rapido_var.set(self._rapido_elegido)
                self._rapido_elegido = None
            self.rapido_chk.state(["disabled"] if forzado else ["!disabled"])
        rapido = gpu or (hasattr(self, "rapido_var") and self.rapido_var.get())
        lento = n > 100_000 and not rapido
        nota = ""
        if cluster:
            self.aviso_var.set("Clúster: reparte los escenarios entre las laptops del hostfile (GPU y CPU de cada una).")
            self.aviso.configure(fg=GRIS)
            return
        if gpu:
            nota = ("\nGPU: requiere una tarjeta NVIDIA y simulador_cuda / simulador_mpi_cuda compilados en WSL."
                    "\nMPI + CUDA: el proceso 0 usa la GPU y los demás la CPU con esos hilos."
                    if "MPI" in motor else
                    "\nGPU: requiere una tarjeta NVIDIA y simulador_cuda compilado en WSL.")
        elif rapido:
            nota = "\nMuestreo rápido: resultados estadísticamente equivalentes, no idénticos a los del estándar."
        self.aviso_var.set("Sin estimación fija: el tiempo se medirá en el equipo que ejecute la simulación." +
                           ("\nAdvertencia: supera los 100 000 escenarios." if lento else "") + nota)
        self.aviso.configure(fg=NARANJA if lento else GRIS)

    def ejecutar(self) -> None:
        if self.trabajo_activo:
            return
        try:
            escenarios = entero_positivo(self.escenarios_var.get())
        except ValueError:
            messagebox.showerror("Valor inválido", "Ingrese una cantidad de escenarios válida.")
            return

        motor = self.motor_var.get()
        config = BASE / self.config_var.get()
        if not config.exists():
            messagebox.showerror("Configuración", f"No existe {config.name}.")
            return

        codigos = {
            "C++ Secuencial": "sec", "C++ OpenMP": "omp", "C++ MPI": "mpi",
            "C++ Híbrido (MPI+OpenMP)": "hib", "Go": "go",
            "C++ CUDA (GPU)": "cuda", "C++ MPI + CUDA + OpenMP": "mpicuda", MOTOR_CLUSTER: "laptops",
        }
        marca = datetime.now().strftime("%m%d_%H%M%S_%f")[:18]
        salida_rel = Path("resultados_interfaz") / f"r_{codigos.get(motor, 'sim')}_{escenarios}_{marca}"

        if motor == MOTOR_CLUSTER:
            self._ejecutar_cluster(escenarios, config, BASE / salida_rel)
            return

        version = {"C++ Secuencial": "secuencial", "C++ OpenMP": "openmp", "C++ MPI": "mpi",
                   "C++ Híbrido (MPI+OpenMP)": "hibrido", "Go": "go",
                   "C++ CUDA (GPU)": "cuda", "C++ MPI + CUDA + OpenMP": "mpi_cuda"}[motor]
        try:
            procesos = entero_positivo(self.procesos_var.get()) if version in {"mpi", "hibrido", "mpi_cuda"} else 1
            hilos = entero_positivo(self.hilos_var.get()) if version in {"openmp", "hibrido", "mpi_cuda"} else 1
        except ValueError:
            messagebox.showerror("Recursos", "Ingrese procesos e hilos enteros positivos.")
            return
        salida = (GO_BASE if version == "go" else BASE) / salida_rel
        # En Windows, OpenMP, MPI, hibrido y las versiones con GPU siempre van por WSL. Secuencial y Go
        # usan su .exe nativo si esta compilado; si no, tambien se lanzan por WSL con el binario de Linux.
        nativo = GO_BASE / "simulador_go.exe" if version == "go" else BASE / "simulador.exe"
        usar_wsl = sys.platform == "win32" and (version in {"openmp", "mpi", "hibrido", "cuda", "mpi_cuda"}
                                                or not nativo.is_file())
        rapido = self.rapido_var.get() and version not in {"go", "cuda", "mpi_cuda"}
        ruta = ruta_a_wsl if usar_wsl else str
        datos = (GO_BASE if version == "go" else BASE) / "datos"
        argumentos = ["ejecutar", "--version", version, "--config", ruta(config), "--datos", ruta(datos),
                      "--salida", ruta(salida), "--escenarios", str(escenarios),
                      "--procesos", str(procesos), "--hilos", str(hilos)]
        if rapido:
            argumentos += ["--muestreo", "rapido"]
        comando = self._comando_s13(argumentos, usar_wsl)
        self._ocupado(True)
        self.progreso.start(12)
        self.estado_var.set(f"Ejecutando {escenarios:,} escenarios con {motor}"
                            f"{' (muestreo rápido)' if rapido else ''}...")
        threading.Thread(target=self._ejecutar_hilo, args=(comando, salida, ROOT), daemon=True).start()

    def _ejecutar_cluster(self, escenarios: int, config: Path, salida: Path) -> None:
        """Lanza simulador_mpi_cuda en todas las laptops del hostfile y carga el resultado."""
        proyecto = self.cluster_var.get().strip()
        if not proyecto.startswith("/"):
            messagebox.showerror("Clúster", "Indique la ruta del proyecto dentro de WSL, por ejemplo\n"
                                            f"{PROYECTO_CLUSTER}")
            return
        usar_wsl = sys.platform == "win32"
        ruta = ruta_a_wsl if usar_wsl else str
        argumentos = ["cluster", "--config", config.name, "--escenarios", str(escenarios),
                      "--salida", ruta(salida), "--proyecto", proyecto]
        comando = self._comando_s13(argumentos, usar_wsl)
        self._ocupado(True)
        self.progreso.start(12)
        self.estado_var.set(f"Ejecutando {escenarios:,} escenarios en el clúster de laptops...")
        threading.Thread(target=self._ejecutar_hilo, args=(comando, salida, ROOT), daemon=True).start()

    def verificar_cluster(self) -> None:
        """Comprueba SSH, GPU, binario, datos y OpenMPI de cada nodo sin simular nada."""
        if self.trabajo_activo:
            return
        proyecto = self.cluster_var.get().strip()
        comando = self._comando_s13(["verificar-cluster", "--proyecto", proyecto], sys.platform == "win32")
        self._ocupado(True)
        self.progreso.start(12)
        self.estado_var.set("Verificando los nodos del clúster...")
        threading.Thread(target=self._verificar_hilo, args=(comando,), daemon=True).start()

    def _verificar_hilo(self, comando: list[str]) -> None:
        try:
            completado = subprocess.run(comando, cwd=ROOT, capture_output=True, text=True, env=ENTORNO_WSL,
                                       encoding="utf-8", errors="replace", check=False, timeout=120)
            if completado.returncode != 0:
                det = completado.stderr.strip() or completado.stdout.strip() or "No se pudo verificar el clúster"
                self.cola.put(("error", explicar_error_wsl(det, comando)))
            else:
                self.cola.put(("verificado", completado.stdout.strip()))
        except subprocess.TimeoutExpired:
            self.cola.put(("error", "El clúster no respondió en 2 minutos. Revise el cable, la otra laptop "
                                    "y el servidor SSH (docs/08_cluster_dos_laptops.md)."))
        except Exception as exc:
            self.cola.put(("error", str(exc)))

    def _comando_s13(self, argumentos: list[str], usar_wsl: bool) -> list[str]:
        entrada = ROOT / "MonteCarlo_Analisis" / "cli.py"
        if usar_wsl:
            return ["wsl", "-d", self.distro_var.get().strip(), "--", "python3", ruta_a_wsl(entrada), *argumentos]
        return [sys.executable, str(entrada), *argumentos]

    def _ocupado(self, valor: bool) -> None:
        self.trabajo_activo = valor
        self.ejecutar_btn.state(["disabled"] if valor else ["!disabled"])
        self.verificar_btn.state(["disabled"] if valor else ["!disabled"])
        self.panel_analisis.campana_btn.state(["disabled"] if valor else ["!disabled"])

    def _lanzar_campana(self, opciones: dict) -> None:
        if self.trabajo_activo:
            return
        marca = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        salida = ROOT / "salidas_s13" / f"campana_{marca}"
        usar_wsl = sys.platform == "win32"
        ruta = ruta_a_wsl if usar_wsl else str
        argumentos = ["campana", "--config", ruta(BASE / self.config_var.get()),
                      "--datos", ruta(BASE / "datos"), "--salida", ruta(salida),
                      "--escenarios", str(opciones["escenarios"]), "--repeticiones", str(opciones["repeticiones"]),
                      "--versiones", *opciones["versiones"]]
        if opciones["p"]:
            argumentos += ["--p", *map(str, opciones["p"])]
        if opciones["hibridos"]:
            argumentos += ["--hibridos", *[f"{p}x{h}" for p, h in opciones["hibridos"]]]
        if opciones["sobresuscripcion"]:
            argumentos.append("--permitir-sobresuscripcion")
        comando = self._comando_s13(argumentos, usar_wsl)
        self._ocupado(True)
        self.progreso.start(12)
        self.estado_var.set("Campaña S13 en curso; consulte la pestaña Análisis S13.")
        threading.Thread(target=self._campana_hilo, args=(comando, salida), daemon=True).start()

    def _campana_hilo(self, comando: list[str], salida: Path) -> None:
        lineas = []
        try:
            with subprocess.Popen(comando, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=ENTORNO_WSL,
                                  text=True, encoding="utf-8", errors="replace", bufsize=1) as proceso:
                for linea in proceso.stdout:
                    lineas.append(linea)
                    self.cola.put(("campana_log", linea.strip()))
                codigo = proceso.wait()
            if codigo:
                raise RuntimeError(explicar_error_wsl("".join(lineas[-30:]), comando))
            self.cola.put(("campana_fin", salida))
        except Exception as exc:
            self.cola.put(("error", f"Campaña: {exc}\nSalidas parciales, si existen: {salida}"))

    def _ejecutar_hilo(self, comando: list[str], salida: Path, cwd: Path) -> None:
        try:
            salida.parent.mkdir(parents=True, exist_ok=True)
            completado = subprocess.run(comando, cwd=cwd, capture_output=True, text=True, env=ENTORNO_WSL,
                                       encoding="utf-8", errors="replace", check=False)
            if completado.returncode != 0:
                det = completado.stderr.strip() or completado.stdout.strip() or "Error al ejecutar simulador"
                self.cola.put(("error", explicar_error_wsl(det, comando)))
            else:
                self.cola.put(("completo", salida))
        except Exception as exc:
            self.cola.put(("error", str(exc)))

    def _procesar_cola(self) -> None:
        try:
            while True:
                tipo, dato = self.cola.get_nowait()
                if tipo == "campana_log":
                    self.panel_analisis.estado_var.set(str(dato))
                    continue
                self.progreso.stop()
                self._ocupado(False)
                if tipo == "completo":
                    carpeta = Path(dato)
                    self.cargar_resultados(carpeta)
                    self.estado_var.set(f"Terminado. Resultados en: {carpeta.name}")
                elif tipo == "verificado":
                    self.estado_var.set("Clúster verificado: todos los nodos responden.")
                    messagebox.showinfo("Clúster verificado", str(dato))
                elif tipo == "campana_fin":
                    self.panel_analisis.cargar_campana(Path(dato))
                    self.estado_var.set(f"Campaña completada: {ruta_visible(dato)}")
                else:
                    self.estado_var.set("La simulación no pudo completarse.")
                    messagebox.showerror("Error", str(dato))
        except queue.Empty:
            pass
        self.after(120, self._procesar_cola)

    def seleccionar_resultados(self, carpeta: Path | None = None) -> None:
        carpeta = carpeta or filedialog.askdirectory(initialdir=ROOT, title="Seleccione carpeta de resultados")
        if carpeta:
            self.cargar_resultados(Path(carpeta))

    def cargar_resultados(self, carpeta: Path) -> None:
        distribucion = carpeta / "distribucion.csv"
        metricas = carpeta / "metricas.csv"
        if not distribucion.exists() or not metricas.exists():
            messagebox.showerror("Resultados incompletos", "La carpeta debe contener distribucion.csv y metricas.csv.")
            return
        try:
            analisis = analizar_ejecucion(carpeta)
            with distribucion.open(newline="", encoding="utf-8") as f:
                self.resultados = list(csv.DictReader(f))
            m = analisis.metricas
        except Exception as exc:
            messagebox.showerror("Error de lectura", str(exc))
            return

        self.carpeta_actual = carpeta
        escenarios = int(float(m["escenarios"]))
        self.escenarios_actual = escenarios
        self.version_actual = m.get("version", carpeta.name)
        total = float(m["segundos_total"])
        cpu = float(m["segundos_cpu"])

        valores = {
            "Escenarios": f"{escenarios:,}".replace(",", " "),
            "Tiempo total": duracion_legible(total),
            "ms / escenario": f"{float(m['ms_por_escenario']):.2f}",
            "Rendimiento": f"{float(m['escenarios_por_segundo']):.0f} esc/s",
            "CPU / pared": ("N/D (Go)" if m["version"] == "go_secuencial" else f"{cpu / total:.2f}"),
            "RSS pico": ("Ver S13 (Go)" if m["version"] == "go_secuencial" else
                         f"{float(m['memoria_pico_mib']):.1f} MiB" if m["memoria_pico_mib"] > 0 else "N/D"),
        }
        for nom, val in valores.items():
            if nom in self.metricas_vars:
                self.metricas_vars[nom].set(val)

        masa = [(int(r["anio"]), int(r["primeras_inversiones"])) for r in self.resultados if int(r["primeras_inversiones"]) > 0]
        con = sum(n for _, n in masa)
        if masa and con:
            media = sum(a * n for a, n in masa) / con
            varianza = sum(n * (a - media) ** 2 for a, n in masa) / con
            sin = escenarios - con
            desviacion = math.sqrt(varianza)
            self.resumen_var.set(
                f"Media: {media:.2f} años  |  Desv.: {desviacion:.2f} años  |  "
                f"Rango: {masa[0][0]}–{masa[-1][0]}  |  Sin inversión: {100 * sin / escenarios:.2f} %"
            )
            self.intervalos = []
            textos = []
            for k in (1, 2, 3):
                desde = round(media - k * desviacion)
                hasta = round(media + k * desviacion)
                p = sum(float(r["probabilidad_anual"]) for r in self.resultados if desde <= int(r["anio"]) <= hasta)
                self.intervalos.append((k, desde, hasta, p))
                textos.append(f"μ±{k}σ ({desde}–{hasta}): {p:.1%}")
            self.intervalos_var.set("Franjas de dispersión empírica (no IC de la media):   " + "   |   ".join(textos))
        else:
            self.intervalos = []
            self.resumen_var.set("No se registraron cruces demográficos dentro del horizonte.")
            self.intervalos_var.set("")

        self._mostrar_reparto(carpeta)
        self.dibujar()
        self.panel_analisis.mostrar_ejecucion(analisis)

    def _mostrar_reparto(self, carpeta: Path) -> None:
        """Tabla de reparto de MPI + CUDA; se oculta si la ejecucion no la trae."""
        self.tree_reparto.delete(*self.tree_reparto.get_children())
        try:
            filas = leer_reparto(carpeta)
        except (OSError, ValueError):
            filas = []
        if not filas:
            self.reparto_frame.pack_forget()
            return
        equipos = list(dict.fromkeys(f["equipo"] for f in filas))
        for f in filas:
            self.tree_reparto.insert("", "end", values=(
                f["proceso"], f["equipo"], f["dispositivo"],
                f"{int(f['escenarios']):,}".replace(",", " "), f"{float(f['porcentaje']):.2f} %",
                f"{float(f['escenarios_por_segundo']):,.0f}".replace(",", " "),
                f"{float(f['segundos_computo']):.2f}"))
        self.tree_reparto.configure(height=min(len(filas), 6))
        if len(equipos) > 1:
            self.reparto_titulo.set(f"REPARTO DEL TRABAJO ENTRE {len(equipos)} EQUIPOS: " + ", ".join(equipos))
            self.version_actual += f" · {len(equipos)} equipos"
        else:
            self.reparto_titulo.set(f"REPARTO DEL TRABAJO EN {equipos[0]}")
        self.reparto_frame.pack(fill="x", pady=(0, 6))

    def dibujar(self) -> None:
        self.anotacion = None
        self.eje.clear()
        self.eje.set_facecolor(BLANCO)
        self.eje.grid(axis="y", color="#ECEFF1", linewidth=0.8, alpha=0.9)
        self.eje.spines[["top", "right"]].set_visible(False)
        self.eje.spines[["left", "bottom"]].set_color("#B0BEC5")

        if not self.resultados:
            self.eje.text(0.5, 0.5, "Sin resultados cargados", transform=self.eje.transAxes, ha="center", va="center", color=GRIS, fontsize=12)
            self.canvas.draw_idle()
            return

        anios = [int(r["anio"]) for r in self.resultados]
        anual = [float(r["probabilidad_anual"]) for r in self.resultados]
        acumulada = [float(r["probabilidad_acumulada"]) for r in self.resultados]

        if self.vista_var.get() == "Probabilidad acumulada":
            self.eje.step(anios, acumulada, where="post", color=AZUL, linewidth=2.5)
            self.eje.scatter(anios, acumulada, color=MENTA, edgecolor=AZUL, s=20, zorder=3)
            self.eje.set_ylabel("F(y) = P(T ≤ y)", color=TEXTO, fontsize=9)
            self.eje.set_ylim(-0.02, 1.04)
        else:
            colores_k = {3: "#E8F5E9", 2: "#E0F2F1", 1: "#E1F5FE"}
            for k, d, h, _ in reversed(self.intervalos):
                self.eje.axvspan(d - 0.45, h + 0.45, color=colores_k[k], alpha=0.7, zorder=0)
            self.eje.fill_between(anios, anual, color=CELESTE, alpha=0.15)
            self.eje.plot(anios, anual, color=AZUL, linewidth=2.4, marker="o", markersize=3.8, markerfacecolor=VERDE, markeredgecolor=AZUL)
            self.eje.set_ylabel("P(T = y)", color=TEXTO, fontsize=9)
            max_y = max(anual) if anual else 1.0
            self.eje.set_ylim(-0.002, max_y * 1.25)

        self.eje.set_xlabel("Primer año de inversión T (A > J)", color=TEXTO, fontsize=9)
        contexto = self.version_actual or "resultados cargados"
        if self.escenarios_actual:
            contexto += f" · {self.escenarios_actual:,} escenarios".replace(",", " ")
        self.eje.set_title(contexto, color=GRIS, fontsize=9, loc="left", pad=8)
        self.figura.tight_layout()
        self.canvas.draw_idle()

    def _mostrar_punto(self, evento) -> None:
        if evento.inaxes != self.eje or evento.xdata is None or not self.resultados:
            return
        fila = min(self.resultados, key=lambda r: abs(int(r["anio"]) - evento.xdata))
        anio = int(fila["anio"])
        anual = float(fila["probabilidad_anual"])
        acumulada = float(fila["probabilidad_acumulada"])
        if self.anotacion is not None:
            self.anotacion.remove()
        y = acumulada if self.vista_var.get() == "Probabilidad acumulada" else anual
        self.anotacion = self.eje.annotate(
            f"Año: {anio}\nP(T = y): {anual:.2%}\nP(T ≤ y): {acumulada:.2%}",
            xy=(anio, y), xytext=(10, 16), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.4", fc=BLANCO, ec=MENTA),
            arrowprops=dict(arrowstyle="->", color=AZUL), color=TEXTO, fontsize=8
        )
        self.canvas.draw_idle()


if __name__ == "__main__":
    app = InterfazMonteCarlo()
    app.mainloop()
