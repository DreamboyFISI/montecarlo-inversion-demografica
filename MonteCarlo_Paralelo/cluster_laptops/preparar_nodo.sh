#!/usr/bin/env bash
# Prepara ESTA laptop como nodo del cluster de simulador_mpi_cuda (docs/08_cluster_dos_laptops.md):
# comprueba la GPU, CUDA, OpenMPI y el servidor SSH, compila simulador_cuda y simulador_mpi_cuda para
# la arquitectura de su GPU y corre las pruebas (modelo, sorteos y GPU = CPU).
# Se ejecuta dentro de WSL, en cada laptop:
#   ./MonteCarlo_Paralelo/cluster_laptops/preparar_nodo.sh
# Variables opcionales:
#   CUDA_HOME         carpeta de CUDA (por defecto /usr/local/cuda; p. ej. /usr/local/cuda-12.9 en la GTX 1050)
#   CUDA_ARCH_EXTRA   opciones extra para nvcc (p. ej. "-Xptxas -O0", ver la seccion de problemas conocidos)
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"          # MonteCarlo_Paralelo
SEC="$(cd "$DIR/../MonteCarlo_Secuencial" && pwd)"
CUDA_HOME="${CUDA_HOME:-/usr/local/cuda}"
NVCC="$CUDA_HOME/bin/nvcc"
export PATH="$PATH:/usr/lib/wsl/lib"   # nvidia-smi de WSL, tambien en sesiones SSH

ok()    { echo "  [OK] $*"; }
aviso() { echo "  [AVISO] $*"; }
falta() { echo "  [FALTA] $*"; exit 1; }

echo "Nodo $(hostname), IP: $(hostname -I 2>/dev/null || echo '?')"
echo "Proyecto: $(cd "$DIR/.." && pwd)   <- debe ser la MISMA ruta en las dos laptops"

# 1. GPU (la expone el controlador de Windows)
command -v nvidia-smi > /dev/null || falta "nvidia-smi no responde en WSL: instala o actualiza el controlador NVIDIA en Windows"
IFS=',' read -r GPU CC DRIVER < <(nvidia-smi --query-gpu=name,compute_cap,driver_version --format=csv,noheader | head -1)
CC="${CC// /}"; DRIVER="${DRIVER// /}"
SM="${CC/./}"
ok "GPU: $GPU (compute capability $CC, sm_$SM), controlador $DRIVER"

# 2. CUDA: CUDA 13 ya no genera codigo para Maxwell/Pascal/Volta (sm < 75), p. ej. la GTX 1050 (sm_61).
[[ -x "$NVCC" ]] || falta "no existe $NVCC: instala cuda-toolkit en WSL o indica CUDA_HOME"
VER="$("$NVCC" --version | sed -n 's/.*release \([0-9]*\.[0-9]*\).*/\1/p')"
MAYOR="${VER%%.*}"
if (( SM < 75 && MAYOR >= 13 )); then
    falta "CUDA $VER no compila para sm_$SM ($GPU). Instala CUDA 12.x (p. ej. 12.9) y ejecuta con CUDA_HOME=/usr/local/cuda-12.9"
fi
ok "nvcc $VER ($NVCC)"

# 3. Compilador anfitrion: CUDA 12 acepta g++ hasta la 14.
CCBIN=""
GCC_MAYOR="$(g++ -dumpversion | cut -d. -f1)"
if (( MAYOR == 12 && GCC_MAYOR > 14 )); then
    for g in g++-14 g++-13; do
        if command -v "$g" > /dev/null; then CCBIN="$g"; break; fi
    done
    [[ -n "$CCBIN" ]] || falta "CUDA 12 no acepta g++ $GCC_MAYOR: sudo apt install g++-14"
    ok "g++ $GCC_MAYOR es muy nuevo para CUDA 12: nvcc usara $CCBIN"
fi

# 4. OpenMPI: la version debe ser la misma en las dos laptops.
command -v mpirun > /dev/null || falta "falta OpenMPI: sudo apt install openmpi-bin libopenmpi-dev"
MPI_VER="$(ompi_info 2> /dev/null | awk -F': *' '/Open MPI:/ {print $2; exit}')"
ok "Open MPI ${MPI_VER:-?} (debe coincidir con la otra laptop)"

# 5. SSH: la laptop principal entra a esta por SSH para lanzar sus procesos.
# Ubuntu reciente usa activacion por socket: sshd no aparece hasta la primera conexion.
if systemctl is-active --quiet ssh.socket 2> /dev/null || systemctl is-active --quiet ssh 2> /dev/null || pgrep -x sshd > /dev/null; then
    ok "servidor SSH activo (puerto $(sed -n 's/^Port[[:space:]]*//p' /etc/ssh/sshd_config | head -1 | grep . || echo 22))"
else
    aviso "servidor SSH apagado: sudo systemctl enable --now ssh.socket (o sudo service ssh start sin systemd)"
fi

# 6. Compilacion para la GPU de esta laptop
echo "Compilando para sm_$SM..."
cd "$DIR"
rm -f gpu_cuda.o simulador_cuda simulador_mpi_cuda
if ! make simulador_cuda simulador_mpi_cuda NVCC="$NVCC" CUDA_HOME="$CUDA_HOME" \
        CUDA_ARCH="-arch=sm_$SM ${CUDA_ARCH_EXTRA:-}" ${CCBIN:+NVCC_CCBIN=$CCBIN} > /tmp/preparar_nodo_make.log 2>&1; then
    tail -20 /tmp/preparar_nodo_make.log
    falta "no compilo (registro completo en /tmp/preparar_nodo_make.log). Si el error es 'exception specification is incompatible' en rsqrt, ver README, seccion de compilacion con GPU"
fi
ok "simulador_cuda y simulador_mpi_cuda compilados"

# 7. Pruebas: modelo, sorteos del nucleo y GPU = CPU (C4) y trayectoria (C5)
if ./simulador_cuda --self-test --config "$SEC/config_incertidumbre.ini" --datos "$SEC/datos" > /tmp/preparar_nodo_pruebas.log 2>&1; then
    grep -E "GPU:|Pruebas de la version CUDA" /tmp/preparar_nodo_pruebas.log
    ok "pruebas superadas: este nodo esta listo"
else
    grep -E "GPU:|FALLIDA|Error" /tmp/preparar_nodo_pruebas.log
    falta "fallaron las pruebas de GPU (ver docs/08_cluster_dos_laptops.md, problemas conocidos)"
fi
