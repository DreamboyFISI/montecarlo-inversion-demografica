# Clúster de dos laptops con GPU (MPI + CUDA + OpenMP)

`simulador_mpi_cuda` puede repartir los escenarios entre **dos laptops reales**, cada una con su GPU y su CPU: una con una RTX 4050 y otra con una GTX 1050. A diferencia del clúster de Docker Compose, que corre en una sola máquina, aquí cada nodo tiene su propia memoria, los resultados viajan por una red física y los dos equipos tienen capacidades distintas.

## 1. Cómo se reparte el trabajo

```
 Laptop principal (RTX 4050)                 Laptop secundaria (GTX 1050)
 ┌───────────────────────────────┐   red    ┌───────────────────────────────┐
 │ proceso 0: GPU RTX 4050       │◄────────►│ proceso 2: GPU GTX 1050       │
 │ proceso 1: CPU, OpenMP        │  MPI/TCP │ proceso 3: CPU, OpenMP        │
 │ escribe los CSV               │          │                               │
 └───────────────────────────────┘          └───────────────────────────────┘
```

- **Una GPU por nodo.** Los procesos de una misma laptop se agrupan con `MPI_Comm_split_type(MPI_COMM_TYPE_SHARED)`. El primero de cada laptop usa la GPU de esa laptop y los demás usan la CPU con OpenMP.
- **Hilos.** Si no se pasa `--hilos`, cada laptop reparte sus núcleos entre sus procesos de CPU y deja libre uno por GPU, que lo ocupa el proceso que la alimenta. Así cada laptop usa sus propios núcleos, aunque tengan cantidades distintas.
- **Balanceo.** Antes de empezar, cada proceso mide su velocidad en una calibración corta (alrededor de 1 s) y los R escenarios se reparten en bloques proporcionales a esas velocidades. La GTX 1050 rinde mucho menos en doble precisión, así que recibe un bloque más chico. `MC_PESO_GPU=40,6` fija a mano el peso de cada GPU, en el orden de los procesos.
- **Resultados.** `MPI_Gatherv` reúne todo en el proceso 0, que es el único que escribe. El escenario r usa siempre la semilla `splitmix64(semilla + r)`, así que la distribución no depende del reparto. En la corrida de 10⁷ de la RTX 4050 (sección 10.5 de `04_sprint3_paralelizacion.md`) y en las pruebas de esta versión en una RTX 5060 Ti (GPU + CPU, varias GPU y solo CPU), `escenarios.csv` salió idéntico byte a byte al de `simulador_cuda`. Entre dos GPU de arquitecturas y versiones de CUDA distintas podría cambiar algún escenario aislado por el redondeo del último bit (ver la prueba C4), sin efecto visible en la distribución.
- **Si una laptop no tiene una GPU que sirva** (no hay GPU, o el ejecutable no trae código para su arquitectura), ese proceso avisa y simula en la CPU, y la corrida continúa.
- `MC_GPU=raiz` vuelve al comportamiento anterior, en el que solo el proceso 0 usa GPU. `MC_GPU=todos` hace que todos los procesos usen GPU y sirve para probar en un solo equipo el reparto entre varias GPU.

## 2. Requisitos de cada laptop

| | Laptop principal (RTX 4050) | Laptop secundaria (GTX 1050) |
|---|---|---|
| Arquitectura | Ada, `sm_89` | Pascal, `sm_61` |
| CUDA en WSL | 12.x o 13.x (la que ya tienen) | **12.x** (p. ej. 12.9): CUDA 13 ya no genera código para Pascal |
| Compilador anfitrión | g++ 15 con CUDA 13 | g++ 14 o 13 con CUDA 12 (`sudo apt install g++-14`) |
| Controlador NVIDIA en Windows | El que soporte su CUDA | La rama 580 es la última que soporta Pascal |
| WSL | **El mismo Ubuntu en las dos**: OpenMPI debe ser la misma versión | |
| Ruta del proyecto | **La misma en las dos**, p. ej. `/opt/montecarlo-inversion-demografica` | |

Paquetes en las dos laptops, dentro de WSL:

```bash
sudo apt install g++ make openmpi-bin libopenmpi-dev openssh-server rsync
```

CUDA 12.9 en la GTX 1050, desde el repositorio de NVIDIA para WSL-Ubuntu (el mismo que se usó para la 13.0):

```bash
sudo apt install cuda-nvcc-12-9 cuda-cudart-dev-12-9
```

En Ubuntu 26.04, las cabeceras de CUDA 12.9 chocan con glibc (`exception specification is incompatible` en `rsqrt`). Se corrige igual que con la 13.0: hay que agregar `noexcept (true)` a las declaraciones `extern` de `rsqrt` y `rsqrtf` en `/usr/local/cuda-12.9/targets/x86_64-linux/include/crt/math_functions.h` (ver README, sección de compilación con GPU).

## 3. Red

1. **Conexión.** Lo más seguro es un **cable de red directo** entre las dos laptops. También sirve conectar las dos a un mismo router o switch. Un Wi-Fi de casa funciona, pero es más lento. En redes de la universidad o públicas suele haber aislamiento de clientes y las laptops no se ven entre sí.
2. **IP fijas** (si es cable directo). En PowerShell como administrador, en cada laptop (en la otra, `192.168.50.2`):
   ```powershell
   New-NetIPAddress -InterfaceAlias "Ethernet" -IPAddress 192.168.50.1 -PrefixLength 24
   ```
3. **Red privada.** Windows marca como pública una red sin identificar y entonces bloquea las conexiones entrantes. Hay que cambiarla a privada:
   ```powershell
   Set-NetConnectionProfile -InterfaceAlias "Ethernet" -NetworkCategory Private
   ```
4. **WSL con la IP de Windows.** En `%UserProfile%\.wslconfig` de cada laptop:
   ```ini
   [wsl2]
   networkingMode=mirrored
   ```
   Después, `wsl --shutdown` y volver a abrir Ubuntu. Sin este paso la otra laptop puede hacer ping a Windows, pero no llega a WSL.
5. **Firewall de WSL.** En modo reflejado, las conexiones que entran a WSL pasan por el firewall de Hyper-V. En las dos laptops, en PowerShell como administrador:
   ```powershell
   Set-NetFirewallHyperVVMSetting -Name '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -DefaultInboundAction Allow
   ```
   Esto lo necesitan las dos laptops, no solo la secundaria: los procesos remotos también abren conexiones hacia la principal.
6. **Comprobación:** `ping 192.168.50.2` desde la principal y `ping 192.168.50.1` desde la secundaria. Windows bloquea el ping por defecto, así que un ping sin respuesta no siempre significa que no haya conexión. La prueba definitiva es el SSH del paso siguiente.

## 4. SSH sin contraseña

`mpirun` arranca los procesos de la laptop secundaria por SSH. En **la secundaria**, dentro de WSL:

```bash
sudo sed -i 's/^#\?Port .*/Port 2222/' /etc/ssh/sshd_config   # 2222: no choca con un OpenSSH de Windows
sudo systemctl daemon-reload                   # Ubuntu abre SSH por socket y lee el puerto de sshd_config
sudo systemctl enable --now ssh.socket
sudo systemctl restart ssh.socket              # sin systemd en WSL: sudo service ssh restart
```

En **la principal**, dentro de WSL:

```bash
ssh-keygen -t ed25519                         # Enter a todo (sin frase de paso)
ssh-copy-id -p 2222 usuario@192.168.50.2      # pide la contraseña una sola vez
cat >> ~/.ssh/config <<'EOF'
Host 192.168.50.2
    Port 2222
    User usuario
EOF
ssh 192.168.50.2 hostname                     # debe responder sin pedir contraseña
```

La sesión de WSL de la laptop secundaria tiene que estar abierta (una terminal de Ubuntu basta). WSL se apaga solo si nadie lo usa.

## 5. Preparar, verificar y ejecutar

En la principal, con el proyecto en la misma ruta que tendrá en la secundaria:

```bash
cd /opt/montecarlo-inversion-demografica/MonteCarlo_Paralelo
cp cluster_laptops/hostfile.ejemplo cluster_laptops/hostfile   # y poner las IP reales; la principal va primero
./cluster_laptops/preparar_nodo.sh               # compila para la RTX 4050 y corre las pruebas de GPU
./cluster_laptops/ejecutar_laptops.sh sincronizar   # copia el código a la secundaria y lo compila allí
./cluster_laptops/ejecutar_laptops.sh verificar     # GPU, binario, datos y OpenMPI de cada nodo, y mpirun hostname
./cluster_laptops/ejecutar_laptops.sh 1000000       # corrida de prueba
./cluster_laptops/ejecutar_laptops.sh 10000000      # 10 millones de escenarios
```

`preparar_nodo.sh` detecta la arquitectura de la GPU (`nvidia-smi`) y compila con `-arch=sm_XY`. En la GTX 1050 hay que indicarle dónde está CUDA 12, por ejemplo `CUDA_HOME=/usr/local/cuda-12.9 ./cluster_laptops/preparar_nodo.sh`; si se usa `sincronizar`, conviene que `/usr/local/cuda` apunte a la 12.9 en esa laptop. El script avisa si la versión de CUDA no sirve para la GPU, elige `g++-14` cuando CUDA 12 no acepta el g++ del sistema y, al final, corre las pruebas C1–C5, entre ellas la que comprueba que la GPU calcula lo mismo que la CPU.

`ejecutar_laptops.sh` llama a `mpirun --hostfile cluster_laptops/hostfile --map-by slot --bind-to none` y limita la comunicación a la red de las laptops (`btl_tcp_if_include` y `oob_tcp_if_include`; por defecto la /24 de la primera IP del hostfile, o la que indique `RED=...`). Los resultados quedan en `MonteCarlo_Paralelo/resultados_laptops/` de la principal.

La salida termina con el reparto, que es lo que conviene mostrar en la presentación:

```
--- Reparto (calibracion, 1.20 s) ---
Proceso 0 [laptop-4050] (GPU NVIDIA GeForce RTX 4050 Laptop GPU): ... escenarios (.. %), velocidad medida ... esc/s, computo ... s
Proceso 1 [laptop-4050] (CPU, 7 hilos): ...
Proceso 2 [laptop-1050] (GPU NVIDIA GeForce GTX 1050): ...
Proceso 3 [laptop-1050] (CPU, 3 hilos): ...
```

Si la calibración fue buena, los cuatro tiempos de cómputo son parecidos. La línea `Version:` de `resumen.txt` indica cuántos nodos y GPU participaron y qué parte de los escenarios hizo cada GPU.

### Desde la interfaz gráfica

`python interfaz.py`, pestaña de simulación, motor **«C++ MPI + CUDA + OpenMP (2 laptops)»**. Usa la copia del proyecto de la ruta indicada (la misma en todas las laptops) y el `cluster_laptops/hostfile` de esa copia, así que antes hay que haber hecho los pasos de arriba. **«Verificar clúster»** equivale a `ejecutar_laptops.sh verificar` y **«Ejecutar Simulación»**, a `ejecutar_laptops.sh <escenarios> <config>`. Al terminar, la tabla de reparto muestra una fila por proceso con su equipo. También se puede lanzar sin ventana:

```bash
python3 MonteCarlo_Analisis/cli.py verificar-cluster
python3 MonteCarlo_Analisis/cli.py cluster --escenarios 1000000 --salida salidas_s13/cluster_1M
```

## 6. Qué medir para el informe

- Una laptop sola (`./docker/ejecutar_cuda.sh 10000000 config_incertidumbre.ini 4 5`, o `ejecutar_laptops.sh` con un hostfile de un solo nodo) frente a las dos laptops, con el mismo R.
- La parte de los escenarios que recibe cada GPU y cada CPU, y si terminan a la vez.
- El costo de la red: `Segundos de espera + comunicacion (MPI_Gatherv)` en `resumen.txt`, por cable y por Wi-Fi. Cada escenario de la laptop secundaria viaja como un `int` y dos `double` (20 bytes).
- Que la distribución del año de inversión no cambia con una o dos laptops.

## 7. Problemas conocidos

| Síntoma | Causa y solución |
|---|---|
| `no kernel image is available for execution on the device` en la GTX 1050 | El binario no trae código para `sm_61`. Hay que compilar en esa laptop con CUDA 12.x (`preparar_nodo.sh`). |
| `CUDA ... no compila para sm_61` | CUDA 13 instalada en la GTX 1050. Instalar CUDA 12.9 y usar `CUDA_HOME=/usr/local/cuda-12.9`. |
| `ssh: connect ... Connection refused` o `timed out` | El servidor SSH no está encendido (`sudo systemctl enable --now ssh.socket`), falta el modo reflejado o la regla de firewall de Hyper-V (paso 3), o la red es pública. |
| `mpirun` se queda colgado al empezar | OpenMPI intenta usar una interfaz que no llega a la otra laptop. Fijar `RED=192.168.50.0/24` y revisar el firewall de las **dos** laptops. |
| Error de versión de OpenMPI o PMIx | Ubuntu distinto en cada laptop. Instalar la misma versión en las dos. |
| `binario: FALTA` o `datos: FALTAN` en `verificar` | La ruta del proyecto no es la misma en las dos laptops. Usar `sincronizar` o copiar el proyecto a la misma ruta. |
| Fallan C4/C5 en una RTX 50xx (Blackwell) con CUDA 13.3 | Encontrado en una RTX 5060 Ti con el controlador 610.88 (fuera de este clúster): con `ptxas` optimizando (`-O1` o más), la trayectoria del escenario 1 sale corrupta y algunos escenarios dan otro año. Con `CUDA_ARCH_EXTRA="-Xptxas -O0"` pasan las 5 pruebas, aunque la GPU rinde menos. En la RTX 4050 con CUDA 12.6 y 13.0 no ocurre. |
