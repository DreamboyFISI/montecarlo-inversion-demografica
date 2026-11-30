#!/usr/bin/env bash
# Cluster de dos laptops con simulador_mpi_cuda (docs/08_cluster_dos_laptops.md). Se ejecuta dentro de
# WSL en la laptop PRINCIPAL (la primera del hostfile: ahi corre el proceso 0, que escribe los resultados).
#
#   ./cluster_laptops/ejecutar_laptops.sh verificar          # SSH, GPU, binario, datos y OpenMPI de cada nodo
#   ./cluster_laptops/ejecutar_laptops.sh sincronizar        # copia el codigo a los demas nodos y los compila
#   ./cluster_laptops/ejecutar_laptops.sh [escenarios=1000000] [config=config_incertidumbre.ini] [procesos]
#   ./cluster_laptops/ejecutar_laptops.sh 10000000           # 10 millones de escenarios
#
# Por defecto procesos = suma de los slots del hostfile (2 + 2): en cada laptop el primer proceso usa la
# GPU y el segundo la CPU, con los nucleos que queden libres (o --hilos $HILOS si se indica).
# Variables opcionales:
#   HOSTFILE   archivo de nodos (por defecto cluster_laptops/hostfile; ver hostfile.ejemplo)
#   RED        red por la que hablan los procesos, p. ej. 192.168.50.0/24 (por defecto, la /24 de la
#              primera IP del hostfile). Evita que OpenMPI intente usar interfaces que no llegan al otro nodo.
#   HILOS      hilos OpenMP de cada proceso de CPU (sin ella, cada nodo reparte sus nucleos)
#   MC_LOTE, MC_PESO_GPU, MC_GPU   se reenvian a todos los procesos (ver src/main_mpi_cuda.cpp)
# Los resultados quedan en MonteCarlo_Paralelo/resultados_laptops/<carpeta> de la laptop principal.
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"          # MonteCarlo_Paralelo
RAIZ="$(cd "$DIR/.." && pwd)"
SEC="$RAIZ/MonteCarlo_Secuencial"
HOSTFILE="${HOSTFILE:-$DIR/cluster_laptops/hostfile}"

[[ -f "$HOSTFILE" ]] || { echo "Falta $HOSTFILE: copia cluster_laptops/hostfile.ejemplo y pon las IP de las laptops."; exit 1; }
mapfile -t NODOS < <(sed 's/#.*//' "$HOSTFILE" | awk 'NF {print $1}')
SLOTS="$(sed 's/#.*//' "$HOSTFILE" | awk 'NF {n = 1; for (i = 2; i <= NF; i++) if ($i ~ /^slots=/) {split($i, s, "="); n = s[2]} t += n} END {print t + 0}')"
(( ${#NODOS[@]} > 0 )) || { echo "El hostfile no tiene nodos."; exit 1; }
if [[ -z "${RED:-}" && "${NODOS[0]}" =~ ^([0-9]+\.[0-9]+\.[0-9]+)\.[0-9]+$ ]]; then RED="${BASH_REMATCH[1]}.0/24"; fi

OPCIONES=(--hostfile "$HOSTFILE" --map-by slot --bind-to none)
if [[ -n "${RED:-}" ]]; then OPCIONES+=(--mca btl_tcp_if_include "$RED" --prtemca oob_tcp_if_include "$RED"); fi
for variable in MC_LOTE MC_PESO_GPU MC_GPU; do
    if [[ -n "${!variable:-}" ]]; then OPCIONES+=(-x "$variable"); fi
done

es_local() { [[ " $(hostname -I) " == *" $1 "* || "$1" == "$(hostname)" || "$1" == localhost ]]; }
en_nodo() {  # en_nodo <nodo> <orden>: ejecuta la orden en el nodo (directamente si es esta laptop)
    if es_local "$1"; then bash -c "$2"; else ssh -o BatchMode=yes -o ConnectTimeout=5 "$1" "$2"; fi
}

case "${1:-}" in
verificar)
    echo "Hostfile: $HOSTFILE (${#NODOS[@]} nodos, $SLOTS procesos); red de MPI: ${RED:-sin fijar}"
    COMPROBAR="echo \"  equipo: \$(hostname)\";
        export PATH=\"\$PATH:/usr/lib/wsl/lib\";
        echo \"  GPU: \$(nvidia-smi --query-gpu=name,compute_cap --format=csv,noheader 2>/dev/null | head -1 || echo ninguna)\";
        echo \"  Open MPI: \$(ompi_info 2>/dev/null | awk -F': *' '/Open MPI:/ {print \$2; exit}')\";
        test -x '$DIR/simulador_mpi_cuda' && echo '  binario: OK' || echo '  binario: FALTA (ejecuta preparar_nodo.sh en ese nodo)';
        ls '$SEC/datos/'*.csv > /dev/null 2>&1 && echo '  datos: OK' || echo '  datos: FALTAN'"
    fallo=0
    for nodo in "${NODOS[@]}"; do
        echo "Nodo $nodo$(es_local "$nodo" && echo ' (esta laptop)'):"
        en_nodo "$nodo" "$COMPROBAR" || { echo "  no responde por SSH (ver docs/08_cluster_dos_laptops.md, paso 4)"; fallo=1; }
    done
    (( fallo == 0 )) || exit 1
    echo "Prueba de mpirun en todos los nodos:"
    mpirun "${OPCIONES[@]}" -np "$SLOTS" hostname
    ;;
sincronizar)
    for nodo in "${NODOS[@]}"; do
        es_local "$nodo" && continue
        echo "Copiando el codigo a $nodo:$RAIZ ..."
        ssh -o BatchMode=yes "$nodo" "mkdir -p '$RAIZ'"
        # Solo fuentes, datos y scripts; los binarios y resultados de cada nodo no se tocan.
        rsync -az \
            --include 'MonteCarlo_Secuencial/' --include 'MonteCarlo_Secuencial/Makefile' \
            --include 'MonteCarlo_Secuencial/*.ini' --include 'MonteCarlo_Secuencial/src/***' \
            --include 'MonteCarlo_Secuencial/datos/***' --include 'MonteCarlo_Paralelo/' \
            --include 'MonteCarlo_Paralelo/Makefile' --include 'MonteCarlo_Paralelo/src/***' \
            --include 'MonteCarlo_Paralelo/cluster_laptops/***' --exclude '*' "$RAIZ/" "$nodo:$RAIZ/"
        echo "Compilando en $nodo ..."
        ssh -o BatchMode=yes "$nodo" "'$DIR/cluster_laptops/preparar_nodo.sh'"
    done
    ;;
*)
    R="${1:-1000000}"
    CONFIG="${2:-config_incertidumbre.ini}"
    P="${3:-$SLOTS}"
    CARPETA="$DIR/resultados_laptops/laptops_np${P}_R${R}_$(date +%Y%m%d_%H%M%S)"
    mkdir -p "$DIR/resultados_laptops"
    echo "mpirun en ${#NODOS[@]} nodos (${NODOS[*]}), $P procesos, R = $R, red ${RED:-sin fijar}"
    mpirun "${OPCIONES[@]}" -np "$P" "$DIR/simulador_mpi_cuda" --config "$SEC/$CONFIG" --datos "$SEC/datos" \
        --salida "$CARPETA" --escenarios "$R" ${HILOS:+--hilos "$HILOS"}
    echo "Resultados en: $CARPETA"
    ;;
esac
