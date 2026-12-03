# montecarlo-inversion-demografica

Proyecto del curso Programación Paralela y Concurrente. Abordamos la paralelización de una simulación Monte Carlo de la inversión demográfica del Perú: el año en que la población de 65 o más años (A) supera a la de menores de 15 (J).

**Estado de los datos: PARAMETROS_CONFIGURADOS.** Falta la ficha técnica de los CSV y la confirmación de algunos supuestos. Los resultados dependen de esos supuestos y no son un pronóstico oficial.

## Contenido

1. [Estructura del repositorio](#estructura-del-repositorio)
2. [Inicio rápido con Docker](#inicio-rápido-con-docker)
3. [Versión secuencial (S7–S9)](#versión-secuencial-s7s9)
4. [Versiones paralelas: OpenMP y MPI (S10)](#versiones-paralelas-openmp-y-mpi-s10)
5. [Clúster MPI con Docker Compose (S10)](#clúster-mpi-con-docker-compose-s10)
   - [Clúster de dos laptops con GPU (MPI + CUDA)](#clúster-de-dos-laptops-con-gpu-mpi--cuda)
6. [Archivos de salida](#archivos-de-salida)
7. [Incertidumbre macro por escenario](#incertidumbre-macro-por-escenario)
8. [Métricas de rendimiento](#métricas-de-rendimiento)
9. [Versión Go](#versión-go)
10. [Clustering de escenarios (S11–S12)](#clustering-de-escenarios-s11s12)
11. [Documentación Scrum](#documentación-scrum)
12. [Análisis de resultados y rendimiento (S13)](#análisis-de-resultados-y-rendimiento-s13)

## Estructura del repositorio

| Carpeta / archivo | Qué contiene | Semana |
|---|---|---|
| `docs/` | Product Backlog, diseño del modelo probabilístico, validación y línea base, paralelización y registro Scrum | S4–S10 |
| `MonteCarlo_Secuencial/src/utilidades.hpp` | Validación y conversión de texto | S7 |
| `MonteCarlo_Secuencial/src/configuracion.*` | Lectura del archivo `.ini` | S7 |
| `MonteCarlo_Secuencial/src/datos.*` | Lectura de los CSV, reparto en edades simples, q anual y fecundidad por año | S7 |
| `MonteCarlo_Secuencial/src/modelo.*` | Núcleo: `simular_anio` (Poisson, binomiales, envejecimiento, balance) | S7 |
| `MonteCarlo_Secuencial/src/escenario.*` | Un escenario completo (`simular_escenario`) y escritura ordenada de `escenarios.csv` / `factores_escenarios.csv`; lo comparten las tres versiones | S10 |
| `MonteCarlo_Secuencial/src/salida.*` | Argumentos, carpeta de salida, distribución, resumen, SVG y métricas; lo comparten las tres versiones | S10 |
| `MonteCarlo_Secuencial/src/pruebas.*` | 14 pruebas controladas con resultado conocido (12 del modelo y 2 del muestreo rápido) | S9 |
| `MonteCarlo_Secuencial/src/grafico.hpp` | Histograma del año de inversión en SVG (`distribucion_anio.svg`) y en texto | S9 |
| `MonteCarlo_Secuencial/src/metricas.hpp` | Tiempo de pared por fase, CPU, memoria pico, ms/escenario, escenarios/s → `metricas.csv` | S9 |
| `MonteCarlo_Secuencial/src/main.cpp` | Bucle Monte Carlo secuencial | S7 |
| `MonteCarlo_Secuencial/datos/` | Los tres CSV originales, sin modificar | S4 |
| `MonteCarlo_Secuencial/config_demostracion.ini` | Parámetros y supuestos de la demostración (tasas fijas) | S7 |
| `MonteCarlo_Secuencial/config_incertidumbre.ini` | Igual, con `sigma_fecundidad=0.05` y `sigma_mortalidad=0.015` | S9 |
| `MonteCarlo_Secuencial/scripts/limpieza_datos.py` | Validación de datos → `datos_procesados/` | S4–S5 |
| `MonteCarlo_Secuencial/scripts/graficos.py` | Gráficos PNG de una ejecución | S7 |
| `MonteCarlo_Secuencial/scripts/linea_base.py` | Línea base secuencial T1 (R = 10³, 10⁴, 10⁵ × 3 repeticiones) → `linea_base/` | S9 |
| `MonteCarlo_Secuencial/datos_procesados/` | Tablas en edades simples y `reporte_calidad_datos.md` | S5 |
| `MonteCarlo_Secuencial/resultados_demo/`, `graficos/` | Ejecución de referencia (1 000 escenarios, semilla 12345) y sus gráficos | S7 |
| `MonteCarlo_Secuencial/resultados_incertidumbre/`, `graficos_incertidumbre/` | 10 000 escenarios con incertidumbre macro y sus gráficos | S9 |
| `MonteCarlo_Secuencial/linea_base/` | T1 medido: `metricas_secuencial.csv`, `metricas_crudas.csv`, `linea_base.md`, `linea_base_tiempos.png` | S9 |
| `MonteCarlo_Secuencial/interfaz.py` | Interfaz gráfica (Tkinter) que ejecuta el simulador C++ (CPU o GPU) o Go y muestra los resultados | extra |
| `MonteCarlo_Paralelo/src/main_openmp.cpp` | Bucle Monte Carlo con OpenMP | S10 |
| `MonteCarlo_Paralelo/src/main_mpi.cpp` | Bucle Monte Carlo con MPI | S10 |
| `MonteCarlo_Paralelo/src/main_hibrido.cpp` | Bucle Monte Carlo híbrido MPI + OpenMP | S11 |
| `MonteCarlo_Paralelo/Makefile` | Compila ambas versiones con los fuentes de `MonteCarlo_Secuencial/src` | S10 |
| `MonteCarlo_Paralelo/scripts/verificar_equivalencia.sh` | Compara los CSV de OpenMP (1, 2, 3, 8 hilos) y MPI (1, 2, 3, 4 procesos) con los del secuencial | S10 |
| `MonteCarlo_Paralelo/scripts/rendimiento.py` | Speedup, eficiencia, costo, Karp-Flatt y Amdahl → `rendimiento/` | S10 |
| `MonteCarlo_Paralelo/docker/Dockerfile` | Imagen Ubuntu 24.04 con g++, OpenMPI y SSH; compila las tres versiones y corre las pruebas | S10 |
| `MonteCarlo_Paralelo/docker-compose.yml`, `hostfile` | Clúster MPI de 4 nodos (contenedores) con 2 CPU cada uno | S10 |
| `MonteCarlo_Paralelo/docker/ejecutar_cluster.sh` | Lanza `mpirun` en el clúster (MPI puro o híbrido); resultados en `resultados_cluster/` | S10–S12 |
| `MonteCarlo_Paralelo/cluster_laptops/` | Clúster de dos laptops con GPU: `hostfile.ejemplo`, `preparar_nodo.sh` (compila para la GPU de cada laptop y la prueba) y `ejecutar_laptops.sh` (verificar, sincronizar y lanzar `mpirun`) | extra |
| `MonteCarlo_Paralelo/resultados_10000000/` | Resumen, distribución, gráfico y métricas de la corrida de 10 millones de escenarios | S12 |
| `MonteCarlo_Go/` | Implementación secuencial alternativa en Go | extra |
| `MonteCarlo_Clustering/` | Segmentación de escenarios (K-Means, Ward, DBSCAN) y perfiles de edad con métricas y gráficos | S11–S12 |
| `MonteCarlo_Analisis/` | Análisis dinámico de cada ejecución, campañas C++ comparables, procedencia e informes exportables | S13 |

## Inicio rápido con Docker

No hace falta instalar compiladores. Desde la raíz del repositorio:

```bash
docker build -f MonteCarlo_Paralelo/docker/Dockerfile -t montecarlo-demografia .
```

La construcción compila el secuencial, OpenMP y MPI y corre las 14 pruebas controladas. Si alguna falla, la imagen no se construye.

```bash
# Verificar que OpenMP y MPI reproducen exactamente al secuencial
docker run --rm -u mpi montecarlo-demografia bash -c 'MPIRUN_OPCIONES=--oversubscribe ./scripts/verificar_equivalencia.sh'

# Secuencial
docker run --rm -u mpi montecarlo-demografia ../MonteCarlo_Secuencial/simulador \
    --config ../MonteCarlo_Secuencial/config_incertidumbre.ini --datos ../MonteCarlo_Secuencial/datos --salida /tmp/sec --escenarios 2000

# OpenMP con 8 hilos
docker run --rm -u mpi montecarlo-demografia ./simulador_omp \
    --config ../MonteCarlo_Secuencial/config_incertidumbre.ini --datos ../MonteCarlo_Secuencial/datos --salida /tmp/omp --escenarios 10000 --hilos 8

# MPI con 4 procesos en un solo contenedor
docker run --rm -u mpi montecarlo-demografia mpirun -np 4 ./simulador_mpi \
    --config ../MonteCarlo_Secuencial/config_incertidumbre.ini --datos ../MonteCarlo_Secuencial/datos --salida /tmp/mpi --escenarios 10000
```

Para conservar los resultados, monta una carpeta del anfitrión con `-v "$PWD/salidas:/salidas:z"` y usa `--salida /salidas/<nombre>`.

## Versión secuencial (S7–S9)

Programa en C++17 que usa un proceso y un hilo, sin MPI ni OpenMP. Es la línea base T1 de las versiones paralelas. Los comandos de esta sección se ejecutan desde `MonteCarlo_Secuencial/`.

### Compilar

En Linux, macOS o WSL (se necesita g++ con C++17):

```bash
make
```

Equivale a `g++ -std=c++17 -O2 -Wall -Wextra -Wpedantic src/*.cpp -o simulador`. Otras plataformas:

- Windows con MinGW: `g++ -std=c++17 -O2 src/*.cpp -o simulador.exe`.
- Visual Studio (Developer Command Prompt): `cl /EHsc /std:c++17 /O2 src\*.cpp /Fe:simulador.exe`.

### Pruebas

```bash
./simulador --self-test --datos datos
```

Deben aparecer las 14 pruebas con `[OK]` y la línea `Pruebas controladas: OK (14 de 14)`.

### Simulación

```bash
./simulador --config config_demostracion.ini --datos datos --salida resultados_1000
```

- `--escenarios N` cambia el número de escenarios sin editar el `.ini`.
- La carpeta de salida debe ser nueva: el programa no sobrescribe resultados.
- En PowerShell usa `.\simulador.exe`.
- Otros objetivos del Makefile: `make test`, `make demo` (1 000 escenarios en `resultados_demo/`) y `make campana` (10 000 escenarios con incertidumbre en `resultados_incertidumbre/`).

### Validar datos y generar gráficos (Python 3 y matplotlib)

```bash
python3 scripts/limpieza_datos.py datos datos_procesados
python3 scripts/graficos.py resultados_1000 datos_procesados graficos_1000
```

### Interfaz gráfica

```bash
python interfaz.py
```

Ejecuta `simulador.exe` (Windows) o `simulador` (Linux/macOS), o bien la versión Go, y presenta los CSV producidos.

En la pestaña de simulación se elige el motor: C++ secuencial, OpenMP, MPI, híbrido, Go, **CUDA (GPU)** o **MPI + CUDA + OpenMP**. La casilla **«Muestreo rápido»** añade `--muestreo rapido` a los motores C++ de CPU; en los dos motores con GPU queda marcada y bloqueada (es su único modo) y en Go, desmarcada. Las ejecuciones con muestreo rápido o con GPU se muestran con un aviso: son estadísticamente equivalentes a las estándar, no idénticas, y no entran en las campañas de speedup de la pestaña S13.

El motor **«C++ MPI + CUDA + OpenMP (2 laptops)»** lanza `simulador_mpi_cuda` en el clúster de laptops (`docs/08_cluster_dos_laptops.md`). Al elegirlo aparece la ruta del proyecto dentro de WSL, que debe ser la misma en todas las laptops (por defecto `/opt/montecarlo-inversion-demografica`), y el botón **«Verificar clúster»**, que comprueba SSH, GPU, binario, datos y OpenMPI de cada nodo. Procesos e hilos se bloquean porque los fijan el hostfile y cada nodo. Al terminar, bajo las tarjetas se muestra el reparto por proceso (equipo, GPU o CPU, escenarios, velocidad y tiempo de cómputo). A `resultados_interfaz` solo se traen los archivos livianos; `escenarios.csv` y `factores_escenarios.csv` quedan en la copia del clúster, en la carpeta que indica `origen_cluster.txt`. Estas ejecuciones no llevan `procedencia.json`, porque intervienen varios equipos.

En Windows, la interfaz lanza OpenMP, MPI, híbrido, CUDA y MPI + CUDA dentro de WSL (distribución `Ubuntu`), así que esos ejecutables deben estar compilados ahí. Secuencial y Go usan su `.exe` nativo (`simulador.exe`, `simulador_go.exe`) si está compilado; si no, también se lanzan por WSL con el binario de Linux (`make secuencial` y `go build -o simulador_go ./cmd/simulador` dentro de WSL). Para los dos de GPU hace falta, además, el compilador `nvcc` (paquete `cuda-toolkit` del repositorio de NVIDIA para WSL-Ubuntu; la GPU la expone el controlador de Windows):

```bash
cd MonteCarlo_Paralelo
make simulador_cuda simulador_mpi_cuda     # no forman parte de make all
```

Combinaciones probadas:

| Entorno | Compilador de CUDA | Notas |
|---|---|---|
| Docker `nvidia/cuda:12.6.3-devel-ubuntu24.04` (`docker/ejecutar_cuda.sh`) | nvcc 12.6, g++ 13 | Sin ajustes |
| WSL Ubuntu 26.04, controlador NVIDIA 582 | nvcc 13.0 (`cuda-nvcc-13-0`, `cuda-cudart-dev-13-0`), g++ 15 | Ver abajo |

En Ubuntu 26.04 la versión de `nvcc` depende del controlador de Windows: las 13.2 y 13.3 compilan sin cambios, pero su código solo lo acepta un controlador más nuevo que el 582 (`the provided PTX was compiled with an unsupported toolchain`); las 12.9, 13.0 y 13.1 las acepta el controlador, pero sus cabeceras chocan con glibc reciente (`exception specification is incompatible` en `rsqrt`). Con el controlador 582 se usó la 13.0 añadiendo `noexcept (true)` a las declaraciones `extern` de `rsqrt` y `rsqrtf` en `/usr/local/cuda-13.0/targets/x86_64-linux/include/crt/math_functions.h`, que es lo que traen las versiones posteriores. Con un controlador actualizado basta instalar la 13.3. `nvcc` debe invocarse por su ruta real (`/usr/local/cuda/bin` en el `PATH` o un script envoltorio), no por un enlace simbólico, porque localiza sus cabeceras a partir de ella. El lanzador equivalente por consola es `python3 MonteCarlo_Analisis/cli.py ejecutar --version cuda|mpi_cuda ...` y, para el muestreo, `--muestreo rapido`.

### Resultado de la ejecución de referencia

Con 1 000 escenarios, 40 años, semilla 12345 y los supuestos de demostración:

- Hubo inversión en los 1 000 escenarios, en el año 2054.
- El balance fue 0 en los 40 años.
- Tardó unos 3 s en un Intel Xeon de 2,8 GHz con g++ 13.3 y -O2 (≈ 3 ms por escenario y 14 MiB de memoria; detalle en `linea_base/`).

## Versiones paralelas: OpenMP, MPI e Híbrido (S10–S11)

Las versiones paralelas usan **el mismo modelo y los mismos fuentes** que la secuencial. Solo cambia cómo se reparten los R escenarios:

| Ejecutable | Paralelismo | Reparto de escenarios | Semana |
|---|---|---|:---:|
| `simulador_omp` | 1 proceso, P hilos (memoria compartida) | `#pragma omp parallel for schedule(dynamic, 16)` | S10 |
| `simulador_mpi` | P procesos, 1 hilo cada uno (memoria distribuida) | Bloques contiguos; `MPI_Gatherv` de los resultados al proceso 0 | S10 |
| `simulador_hibrido` | P procesos × H hilos (distribuida + compartida) | Bloques contiguos por proceso; `#pragma omp parallel for` local; `MPI_Gatherv` al 0 | S11 |

Cada escenario r tiene su propio generador con semilla `splitmix64(semilla + r)`, así que su resultado no depende de quién lo calcule. Por eso **los CSV de resultados son idénticos byte a byte a los del secuencial** con cualquier número de hilos o procesos, y así se verifica que la paralelización es correcta. El diseño completo está en `docs/04_sprint3_paralelizacion.md`.

### Compilar en Linux / WSL

Se necesitan g++ con OpenMP y OpenMPI:

- Ubuntu / WSL: `sudo apt install g++ make openmpi-bin libopenmpi-dev`
- Fedora: `sudo dnf install gcc-c++ make openmpi-devel`

Desde `MonteCarlo_Paralelo/`:

```bash
make all secuencial      # simulador_omp, simulador_mpi, simulador_hibrido y ../MonteCarlo_Secuencial/simulador
make verificar           # CSV de OpenMP, MPI e Híbrido idénticos a los del secuencial
./simulador_omp --config ../MonteCarlo_Secuencial/config_demostracion.ini --datos ../MonteCarlo_Secuencial/datos \
    --salida resultados_omp --hilos 4
mpirun -np 4 ./simulador_mpi --config ../MonteCarlo_Secuencial/config_demostracion.ini --datos ../MonteCarlo_Secuencial/datos \
    --salida resultados_mpi
mpirun -np 2 ./simulador_hibrido --config ../MonteCarlo_Secuencial/config_demostracion.ini --datos ../MonteCarlo_Secuencial/datos \
    --salida resultados_hibrido --hilos 4
```

- Sin `--hilos`, OpenMP usa `OMP_NUM_THREADS` o el número de CPU lógicas.
- OpenMPI solo ofrece por defecto un slot por núcleo físico. Para usar todas las CPU lógicas agrega `--use-hwthread-cpus --bind-to none`. Sin `--bind-to none`, los procesos 0 y 1 quedan fijados a los dos hilos de hardware del mismo núcleo y MPI con 2 procesos rinde como con 1.

## Clúster MPI con Docker Compose (S10)

Desde `MonteCarlo_Paralelo/`:

```bash
docker compose up -d --build              # nodo1 (maestro) ... nodo4, red "cluster", SSH sin contraseña
./docker/ejecutar_cluster.sh 8 10000      # mpirun -np 8 --map-by node: 2 procesos por nodo
docker compose down
```

Los resultados aparecen en `MonteCarlo_Paralelo/resultados_cluster/mpi_np8_R10000_<fecha>/` del anfitrión. El tercer argumento opcional es el `.ini` (por defecto `config_incertidumbre.ini`).

Detalles del clúster:

- Los 4 contenedores salen de la misma imagen y comparten la clave SSH del usuario `mpi`. Es adecuado para un laboratorio, no para producción.
- `OMPI_MCA_btl_vader_single_copy_mechanism=none` es necesario porque Docker restringe `ptrace`, que usa el mecanismo CMA de memoria compartida de OpenMPI.
- `btl_tcp_if_include=eth0` hace que la comunicación entre nodos use la red del clúster.
- Cada nodo tiene `cpus: 2` y el `hostfile` declara `slots=2`.

## Clúster de dos laptops con GPU (MPI + CUDA)

`simulador_mpi_cuda` también corre en un clúster real de dos laptops: una con una RTX 4050 y otra con una GTX 1050, conectadas por cable o por la misma red local. En cada laptop, el primer proceso usa su GPU y los demás su CPU con OpenMP. La calibración reparte los escenarios según la velocidad de cada proceso, y el proceso 0 (en la laptop principal) reúne y escribe los resultados. Dentro de WSL, en la laptop principal:

```bash
cd MonteCarlo_Paralelo
cp cluster_laptops/hostfile.ejemplo cluster_laptops/hostfile      # IP de las laptops, la principal primero
./cluster_laptops/preparar_nodo.sh                  # compila para la GPU de esta laptop y corre las pruebas
./cluster_laptops/ejecutar_laptops.sh sincronizar   # copia el código a la otra laptop y lo compila allí
./cluster_laptops/ejecutar_laptops.sh verificar     # SSH, GPU, binario, datos y OpenMPI de cada nodo
./cluster_laptops/ejecutar_laptops.sh 10000000      # resultados en resultados_laptops/
```

Las dos laptops necesitan el mismo Ubuntu en WSL (la misma versión de OpenMPI), el proyecto en la misma ruta, WSL en modo de red reflejado y SSH sin contraseña. La GTX 1050 (Pascal, `sm_61`) necesita **CUDA 12.x**, porque CUDA 13 ya no genera código para esa arquitectura. La guía completa (red, firewall, SSH, CUDA y problemas conocidos) está en `docs/08_cluster_dos_laptops.md`.

## Archivos de salida

Las tres versiones escriben los mismos archivos:

| Archivo | Contenido |
|---|---|
| `resumen.txt` | Conteos, probabilidades, año mínimo, medio y máximo de inversión, tiempos, métricas e histograma en texto |
| `distribucion_anio.svg` | Gráfico de barras de p(T = y) con media y desviación (se abre en el navegador o se inserta en Word/PowerPoint) |
| `escenarios.csv` | Un registro por escenario con su primer año de inversión (vacío si no ocurrió) |
| `distribucion.csv` | Frecuencia, probabilidad anual y acumulada por año |
| `factores_escenarios.csv` | Solo con sigma > 0: factor de fecundidad y de mortalidad sorteados en cada escenario |
| `trayectoria_escenario_1.csv` | Año a año del escenario 1: población, nacimientos, defunciones, J, A, λ y balance |
| `metricas.csv` | Una fila con las métricas de rendimiento (ver más abajo) |
| `config_usada.ini`, `parametros_efectivos.txt` | Configuración usada y parámetros efectivos |

## Incertidumbre macro por escenario

Con las tasas fijas de los CSV, el único azar son los sorteos Poisson y binomiales. Sobre 33 millones de personas ese azar es tan pequeño que el año de inversión cae siempre en 2054. Para obtener una distribución del año, el `.ini` admite dos claves opcionales (por defecto 0):

```ini
sigma_fecundidad=0.05    # factor_fec  ~ N(1, 0.05)  multiplica f(a, y) durante todo el escenario
sigma_mortalidad=0.015   # factor_mort ~ N(1, 0.015) multiplica q(a, s), acotado a [0, 1]
```

Los dos factores se sortean una vez por escenario, antes de los 40 años, con el generador de ese escenario, y quedan registrados en `factores_escenarios.csv`. Con sigma = 0 no se consume ningún número aleatorio y la ejecución es idéntica byte a byte a la de referencia.

Ejemplo con `config_incertidumbre.ini` y 10 000 escenarios:

- media 2054,5 y desviación de 2,3 años;
- rango 2046–2065;
- 0,75 % de escenarios sin inversión en el horizonte;
- gráfico en `graficos_incertidumbre/06_distribucion_anio.png`.

Ejemplo masivo con `config_incertidumbre.ini` y **1 000 000 de escenarios** (Sprint 3, S12 en `MonteCarlo_Secuencial/resultados_1000000/`):

- **Tiempo de ejecución (Tp)**: 266,7 s (4,4 min) con `simulador_omp` (12 hilos);
- **Throughput**: 3 749 escenarios/s (149 965 escenario-años/s);
- **Distribución**: media 2054,50 años, desviación 2,30 años, rango extendido 2044–2065;
- **Sin inversión en el horizonte**: 6 585 de 1 000 000 (0,66 %);
- **Memoria pico (RSS)**: 27,5 MiB (escalabilidad O(1) de memoria por hilo).

Ejecución de **10 000 000 de escenarios** (PB-09, S12) con `simulador_hibrido` en el clúster Docker, 4 procesos × 2 hilos (`MonteCarlo_Paralelo/resultados_10000000/`):

```bash
cd MonteCarlo_Paralelo
docker compose up -d --build
./docker/ejecutar_cluster.sh 4 10000000 config_incertidumbre.ini 2   # el cuarto argumento son los hilos por proceso
```

- **Tiempo de ejecución (Tp)**: 2 188 s (36,5 min); CPU/pared = 7,90 con 8 núcleos;
- **Throughput**: 4 570 escenarios/s;
- **Distribución**: media 2054,504 años, desviación 2,304 años, rango 2043–2065;
- **Error estándar de la media**: 0,00073 años (IC 95 %: 2054,5027–2054,5056);
- **Sin inversión en el horizonte**: 65 230 de 10 000 000 (0,652 %);
- **Memoria pico (RSS)**: 254 MiB (el proceso 0 reúne los 10⁷ resultados).

Con el quinto argumento `rapido` (`./docker/ejecutar_cluster.sh 4 10000000 config_incertidumbre.ini 2 rapido`) la misma corrida tarda **383,7 s (6,4 min)**, y **243,1 s (4,1 min)** con 4 × 4 hilos y `-O3 -march=native` (`CPUS_POR_NODO=4 OPTIMIZACION="-O3 -march=native -ffp-contract=off" docker compose up -d --build`): el simulador recibe `--muestreo rapido`, que usa una binomial exacta de bajo costo (inversión/BTRS) y corta cada escenario en su primera inversión. El resultado es estadísticamente equivalente al estándar (media 2054,504, desviación 2,304, sin inversión 0,652 %), pero no idéntico byte a byte; el modo estándar sigue siendo el predeterminado. Detalle en `docs/04_sprint3_paralelizacion.md`, sección 9.1, y archivos en `MonteCarlo_Paralelo/resultados_10000000_rapido/`.

**Versión CUDA (extra).** `simulador_cuda` ejecuta un hilo de GPU por escenario y completa los mismos 10 000 000 de escenarios en **158,2 s (2,6 min)** en una RTX 4050 Laptop (`./docker/ejecutar_cuda.sh 10000000`, desde `MonteCarlo_Paralelo/`). Usa otro generador (xoroshiro128++), así que es estadísticamente equivalente a las versiones de CPU, no idéntica. `simulador_mpi_cuda` combina MPI + CUDA + OpenMP (en cada equipo, el primer proceso en la GPU y los demás en la CPU, con reparto proporcional a la velocidad medida de cada uno; también en dos laptops, ver `docs/08_cluster_dos_laptops.md`) y baja a **123,1 s (2,1 min)** con `./docker/ejecutar_cuda.sh 10000000 config_incertidumbre.ini 4 5`. Detalle en `docs/04_sprint3_paralelizacion.md`, sección 10, y archivos en `MonteCarlo_Paralelo/resultados_10000000_cuda/` y `resultados_10000000_mpi_cuda/`.

Los CSV por escenario de esta corrida (149 MB y 327 MB) no se versionan; el detalle está en `docs/04_sprint3_paralelizacion.md`, sección 9.

Los sigmas son supuestos didácticos.

## Métricas de rendimiento

Cada ejecución mide y guarda en `resumen.txt` y `metricas.csv`:

| Métrica | Cómo se mide | Para qué sirve |
|---|---|---|
| Tiempo de pared (total y por fases) | `std::chrono::steady_clock`; en MPI, `MPI_Wtime` en el proceso 0 tras un `MPI_Barrier` | T1 y Tp del speedup S(p) = T1 / Tp |
| Tiempo de CPU | `std::clock`; suma todos los hilos en OpenMP y todos los procesos en MPI | CPU/pared ≈ P indica que todos trabajaron |
| Tiempo por escenario | T_simulación / R (ms) | Costo unitario; permite estimar Tp para cualquier R |
| Rendimiento (throughput) | R / T_simulación (escenarios/s) | Comparar ejecuciones con distinto R |
| Memoria pico (RSS) | `getrusage`; en MPI, el máximo por proceso | Comprobar que no crece con R y dimensionar los procesos MPI |
| Espera + comunicación (solo MPI) | Máximo, entre procesos, del tiempo desde que terminan su bloque hasta que concluye el `MPI_Gatherv` | Mide el desbalance más la comunicación |

En `metricas.csv`, la columna `version` vale `secuencial`, `openmp` o `mpi`, y `procesos`/`hilos` registran P.

### Línea base secuencial T1 (S9)

Desde `MonteCarlo_Secuencial/` (3 tamaños × 3 corridas, unos 17 minutos):

```bash
python3 scripts/linea_base.py --salida linea_base
python3 scripts/linea_base.py --solo-informe --salida linea_base   # rehace tabla y gráfico sin ejecutar
```

El resultado medido (Intel Xeon 2,8 GHz, g++ 13.3 -O2) está en `linea_base/linea_base.md`.

### Speedup de OpenMP y MPI (S10)

Desde `MonteCarlo_Paralelo/`. El script vuelve a medir T1 junto a cada Tp, intercalando las corridas en la misma máquina:

```bash
python3 scripts/rendimiento.py --escenarios 10000 --repeticiones 3 --salida rendimiento
# o en Docker:
docker run --rm -u mpi -v "$PWD/rendimiento:/out:z" montecarlo-demografia \
    python3 scripts/rendimiento.py --escenarios 10000 --repeticiones 3 --salida /out
```

Calcula:

- speedup S(p) = T1/Tp;
- eficiencia E(p) = S(p)/p;
- costo C(p) = p·Tp;
- fracción secuencial de Karp–Flatt f = (1/S − 1/p)/(1 − 1/p);
- cota de Amdahl S_máx = 1/f.

La medición de S10 está en `MonteCarlo_Paralelo/rendimiento/rendimiento.md` y se analiza en `docs/04_sprint3_paralelizacion.md`.

## Versión Go

`MonteCarlo_Go/` es una implementación secuencial en Go del mismo modelo. Se mantiene separada para comparar lenguaje, tiempo y memoria sin mezclar fuentes:

- `cmd/simulador/`: configuración, carga de datos, modelo y ejecutable;
- `datos/`: copia de los tres CSV de entrada;
- `config_demostracion.ini` y `config_incertidumbre.ini`: configuraciones equivalentes a las de C++.

Desde `MonteCarlo_Go/`, en Windows:

```powershell
go build -o simulador_go.exe ./cmd/simulador
.\simulador_go.exe --config config_incertidumbre.ini --datos datos --salida resultados_go --escenarios 10000
```

Usa las mismas ecuaciones demográficas, distribuciones Poisson y binomial exactas y formatos de salida. Go y C++ usan generadores y algoritmos aleatorios diferentes, así que los escenarios individuales no coinciden byte a byte. La comparación debe hacerse sobre la distribución agregada.

## Clustering de escenarios (S11–S12)

Módulo de segmentación de los 10 000 escenarios con incertidumbre macro y de perfiles de edad simple en regímenes demográficos.

```bash
# Instalar dependencias
pip install -r MonteCarlo_Clustering/requirements.txt

# Clustering de escenarios (Parte A)
python3 MonteCarlo_Clustering/scripts/clustering_escenarios.py \
    MonteCarlo_Secuencial/resultados_incertidumbre MonteCarlo_Clustering/resultados_clustering \
    --carpeta-graficos MonteCarlo_Clustering/graficos_clustering

# Clustering de perfiles de edades simples (Parte B)
python3 MonteCarlo_Clustering/scripts/clustering_edades.py \
    MonteCarlo_Secuencial/datos_procesados MonteCarlo_Clustering/resultados_edades \
    --carpeta-graficos MonteCarlo_Clustering/graficos_edades
```

- La carpeta de salida debe ser nueva: el script no sobrescribe resultados existentes.
- Resultados y métricas en `MonteCarlo_Clustering/resultados_clustering/` y `resultados_edades/`.
- Documento técnico y metodológico en `docs/06_clustering.md`.

## Documentación Scrum

| Documento | Semana |
|---|---|
| `docs/01_product_backlog.md`: visión, roles, Definición de Hecho, backlog priorizado y criterios de aceptación | S4 |
| `docs/02_diseno_modelo_probabilistico.md`: estado, transiciones, incertidumbre macro, estimadores, semillas y supuestos | S5–S6 |
| `docs/03_validacion_linea_base.md`: verificación, coherencia estadística, convergencia Monte Carlo y T1 | S9 |
| `docs/04_sprint3_paralelizacion.md`: análisis de Foster, OpenMP, MPI, Docker, verificación, rendimiento y ejecución de 10 millones de escenarios | S10–S12 |
| `docs/05_registro_scrum.md`: Sprint Planning y Review de los sprints 1–3 | S4–S12 |
| `docs/06_clustering.md`: clustering de escenarios (K-Means, Hierarchical, DBSCAN), perfiles de edad, análisis de sensibilidad y estabilidad | S11–S12 |
| `docs/07_analisis_s13.md`: metodología estadística, comparabilidad, campañas e interfaz de análisis | S13 |
| `docs/cronograma.png`: cronograma Scrum del proyecto; se regenera con `python docs/generar_cronograma.py` | S4–S15 |

## Análisis de resultados y rendimiento (S13)

La pestaña **«4. Análisis S13»** de `python interfaz.py` analiza la ejecución que se acaba
de completar o cargar. Presenta probabilidades, cuantiles, error Monte Carlo, intervalos
y límites del modelo; permite exportar Markdown, CSV, JSON y PNG.

La comparación de rendimiento se hace con una **campaña separada**, en el mismo equipo
y entorno, con T1 secuencial, repeticiones y comprobación de resultados equivalentes.
Incluye OpenMP, MPI e híbrido, con speedup, eficiencia, costo, Karp–Flatt y Amdahl.
No usa tiempos fijos de otras computadoras. Las salidas históricas sin procedencia
se analizan de forma descriptiva, sin inventar un speedup.

Desde la raíz, dentro de WSL/Linux y con los C++ compilados:

```bash
# Leer los resultados guardados de S12, sin volver a simular 10 millones
python -m MonteCarlo_Analisis analizar MonteCarlo_Paralelo/resultados_10000000 \
    --salida salidas_s13/mi_informe_10m

# Campaña pequeña; aumentar R y ajustar trabajadores para la medición final
python -m MonteCarlo_Analisis campana --escenarios 1000 --repeticiones 3 \
    --p 1 2 --hibridos 1x2 --salida salidas_s13/mi_campana

# Pruebas sin dependencias gráficas
python -m unittest discover -s tests -v
```

Las carpetas de salida deben ser nuevas. Las campañas locales en `salidas_s13/`
no se suben automáticamente a Git. Python 3.10+; Matplotlib solo para gráficos/interfaz.
Consulte [la metodología y los límites](docs/07_analisis_s13.md), especialmente las
diferencias entre dispersión, IC de la media, CPU/pared y speedup.
