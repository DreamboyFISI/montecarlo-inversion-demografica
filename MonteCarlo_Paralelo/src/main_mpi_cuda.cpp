// main_mpi_cuda.cpp
// Simulacion Monte Carlo de la inversion demografica del Peru. Version heterogenea MPI + CUDA + OpenMP:
// en cada nodo (equipo) el primer proceso simula su bloque en la GPU de ese nodo y los demas procesos
// del nodo simulan los suyos en la CPU con OpenMP. Con un solo equipo es el caso de siempre (el proceso
// 0 en la GPU y el resto en la CPU); con dos laptops, cada una aporta su GPU y su CPU.
//
// 1. Todos los procesos ejecutan el MISMO nucleo (nucleo_cuda.hpp, funciones __host__ __device__): el
//    escenario r usa el generador xoroshiro128++ sembrado con splitmix64(semilla + r) lo simule quien
//    lo simule. La GPU y la CPU solo difieren en el redondeo del ultimo bit de algunas funciones
//    matematicas (prueba C4 de simulador_cuda: mismo anio de inversion en todos los escenarios probados),
//    asi que el resultado no depende de como se repartan los escenarios ni de cuantas GPU haya.
// 2. Balanceo de carga: los recursos no son iguales (p. ej. una RTX 4050 y una GTX 1050, CPU distintas),
//    asi que los bloques tampoco. Cada proceso mide su velocidad con una calibracion corta (escenarios
//    por segundo) y los R escenarios se reparten en bloques contiguos proporcionales a esas velocidades.
//    MC_PESO_GPU fija el reparto a mano.
// 3. MPI_Gatherv reune los resultados en el proceso 0, que escribe los CSV en orden r = 0..R-1.
//
// Uso:
//   mpirun -np P [--hostfile h] --bind-to none ./simulador_mpi_cuda --config config.ini [--datos d]
//          [--salida s] [--escenarios N] [--hilos H]
//   Sin --hilos, cada nodo reparte sus nucleos entre sus procesos de CPU (dejando uno por cada GPU,
//   que lo ocupa el proceso que la alimenta); con --hilos H todos los procesos de CPU usan H hilos.
//   Variables opcionales:
//     MC_GPU      "nodo" (por defecto): el primer proceso de cada nodo usa la GPU de ese nodo;
//                 "raiz": solo el proceso 0 usa GPU (comportamiento anterior);
//                 "todos": todos los procesos usan GPU (comparten la del nodo; sirve para probar en un
//                 solo equipo el reparto entre varias GPU).
//     MC_LOTE     escenarios por lote de GPU (por defecto 262144).
//     MC_PESO_GPU velocidad de cada GPU relativa a la de UN proceso de CPU, en el orden de los procesos
//                 con GPU, separadas por comas (p. ej. "40,6"); un solo valor vale para todas. Sin ella
//                 se calibra. Con calibracion el tamano de los bloques varia un poco de una corrida a
//                 otra; con MC_PESO_GPU es fijo.
//   Si un nodo no tiene GPU utilizable, su proceso pasa a la CPU con un aviso y la corrida sigue.
#include <mpi.h>
#include <omp.h>

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "cuda_comun.hpp"
#include "escenario.hpp"
#include "gpu.hpp"
#include "pruebas.hpp"
#include "salida.hpp"

namespace {

constexpr int LARGO_NOMBRE = 256;   // nombre de la GPU
constexpr int LARGO_EQUIPO = 128;   // nombre del nodo
constexpr double SEGUNDOS_CALIBRACION_GPU = 1.0;

// Limites de los bloques contiguos: el proceso k simula [limites[k], limites[k+1]).
// Reparto proporcional a las velocidades, redondeando los limites acumulados.
std::vector<Conteo> repartir(Conteo R, const std::vector<double>& velocidad) {
    double total = 0;
    for (const double v : velocidad) total += v;
    std::vector<Conteo> limites(velocidad.size() + 1, 0);
    double acumulada = 0;
    for (std::size_t k = 0; k < velocidad.size(); ++k) {
        acumulada += velocidad[k];
        limites[k + 1] = std::max(limites[k], Conteo(std::llround(double(R) * acumulada / total)));
    }
    limites.back() = R;
    return limites;
}

// Reune en el proceso 0 los bloques de todos; cada escenario ocupa por_escenario elementos.
template <typename T>
std::vector<T> reunir(const std::vector<T>& local, MPI_Datatype tipo, int por_escenario,
                      const std::vector<Conteo>& limites, int rango) {
    const int p = int(limites.size()) - 1;
    std::vector<int> conteos, desplazamientos;
    std::vector<T> total;
    if (rango == 0) {
        conteos.resize(p);
        desplazamientos.resize(p);
        for (int k = 0; k < p; ++k) {
            conteos[k] = int((limites[k + 1] - limites[k]) * por_escenario);
            desplazamientos[k] = int(limites[k] * por_escenario);
        }
        total.resize(std::size_t(limites.back()) * std::size_t(por_escenario));
    }
    MPI_Gatherv(local.data(), int(local.size()), tipo, total.data(), conteos.data(), desplazamientos.data(), tipo, 0,
                MPI_COMM_WORLD);
    return total;
}

// Reune en el proceso 0 un texto de largo fijo de cada proceso.
std::vector<std::string> reunir_textos(const std::string& mio, int largo, int procesos) {
    std::vector<char> local(std::size_t(largo), '\0'), todos(std::size_t(largo) * std::size_t(procesos), '\0');
    std::strncpy(local.data(), mio.c_str(), std::size_t(largo) - 1);
    MPI_Gather(local.data(), largo, MPI_CHAR, todos.data(), largo, MPI_CHAR, 0, MPI_COMM_WORLD);
    std::vector<std::string> salida;
    for (int k = 0; k < procesos; ++k) salida.emplace_back(&todos[std::size_t(k) * std::size_t(largo)]);
    return salida;
}

// Simula en la CPU (OpenMP) los escenarios [inicio, inicio + n) con el nucleo comun.
void simular_cpu(const DatosGpu& d, const std::vector<double>& f, Conteo inicio, Conteo n, int* pasos, double* factores) {
#pragma omp parallel for schedule(dynamic, 64)
    for (Conteo i = 0; i < n; ++i)
        pasos[i] = mc_simular_escenario(d, f.data(), std::uint64_t(inicio + i), &factores[2 * i], &factores[2 * i + 1],
                                        nullptr);
}

// Simula en la GPU, por lotes, los escenarios [inicio, inicio + n).
void simular_gpu(Conteo inicio, Conteo n, int lote, int* pasos, double* factores) {
    for (Conteo hecho = 0; hecho < n; hecho += lote) {
        const int m = int(std::min<Conteo>(lote, n - hecho));
        exigir_gpu(gpu_simular_lote(static_cast<unsigned long long>(inicio + hecho), m, pasos + hecho,
                                    factores + 2 * hecho));
    }
}

// Pesos de MC_PESO_GPU: "40" o "40,6". Devuelve el peso de la GPU numero indice (0, 1, ...).
double peso_gpu(const char* texto, int indice) {
    std::vector<double> pesos;
    std::stringstream entrada(texto);
    std::string parte;
    while (std::getline(entrada, parte, ',')) {
        const double peso = leer_real(parte);
        exigir(peso > 0.0 && peso <= 1e6, "MC_PESO_GPU fuera de limites");
        pesos.push_back(peso);
    }
    exigir(!pesos.empty(), "MC_PESO_GPU vacia");
    return pesos[std::size_t(std::min<int>(indice, int(pesos.size()) - 1))];
}

}  // namespace

int main(int argc, char** argv) {
    int proporcionado = 0;
    MPI_Init_thread(&argc, &argv, MPI_THREAD_FUNNELED, &proporcionado);
    int rango = 0, procesos = 1;
    MPI_Comm_rank(MPI_COMM_WORLD, &rango);
    MPI_Comm_size(MPI_COMM_WORLD, &procesos);
    const bool raiz = rango == 0;  // el proceso 0 es el unico que escribe

    // Topologia: los procesos que comparten memoria forman un nodo (un equipo).
    MPI_Comm nodo;
    MPI_Comm_split_type(MPI_COMM_WORLD, MPI_COMM_TYPE_SHARED, rango, MPI_INFO_NULL, &nodo);
    int rango_nodo = 0, procesos_nodo = 1;
    MPI_Comm_rank(nodo, &rango_nodo);
    MPI_Comm_size(nodo, &procesos_nodo);
    char equipo_c[MPI_MAX_PROCESSOR_NAME] = "";
    int largo_equipo = 0;
    MPI_Get_processor_name(equipo_c, &largo_equipo);
    const std::string equipo(equipo_c);

    try {
        const Argumentos args = leer_argumentos(argc, argv, true);
        if (args.ayuda || args.pruebas) {
            if (raiz) {
                if (args.ayuda) imprimir_ayuda("mpirun -np P simulador_mpi_cuda", true);
                else ejecutar_pruebas(args.datos);
            }
            MPI_Comm_free(&nodo);
            MPI_Finalize();
            return 0;
        }
        const char* modo_texto = std::getenv("MC_GPU");
        const std::string modo_gpu = modo_texto ? modo_texto : "nodo";
        exigir(modo_gpu == "nodo" || modo_gpu == "raiz" || modo_gpu == "todos",
               "MC_GPU debe ser \"nodo\", \"raiz\" o \"todos\"");

        // ---------------- 1. Configuracion, datos y GPU ----------------
        Configuracion c = configuracion_efectiva(args);
        c.muestreo_rapido = true;  // el nucleo comun solo existe con muestreo rapido
        Metricas metricas;
        metricas.escenarios = c.escenarios;
        metricas.horizonte = c.horizonte;
        metricas.procesos = procesos;
        metricas.etiqueta = "MPI + CUDA + OpenMP, Tp";

        MPI_Barrier(MPI_COMM_WORLD);
        const double inicio_total = MPI_Wtime();
        const DatosModelo datos = cargar_datos_modelo(args.datos, c);
        std::vector<double> fecundidad;
        const DatosGpu dg = a_datos_gpu(datos, c, fecundidad);
        const int lote = tamano_lote();

        // Que proceso usa GPU: el primero de cada nodo (o segun MC_GPU). Si la GPU de ese
        // nodo no sirve (no hay, o el ejecutable no trae codigo para su arquitectura), pasa a la CPU.
        const bool candidato = modo_gpu == "todos" || (modo_gpu == "raiz" ? raiz : rango_nodo == 0);
        char nombre_gpu[LARGO_NOMBRE] = "";
        int usa_gpu = 0;
        if (candidato) {
            if (const char* error = gpu_iniciar(dg, fecundidad.data(), lote, nombre_gpu, sizeof(nombre_gpu))) {
                gpu_liberar();
                std::cerr << "Aviso (proceso " << rango << ", " << equipo << "): no se puede usar la GPU (" << error
                          << "); este proceso simula en la CPU.\n";
                nombre_gpu[0] = '\0';
            } else {
                usa_gpu = 1;
            }
        }
        metricas.segundos_carga = MPI_Wtime() - inicio_total;

        // Hilos: los procesos de CPU de cada nodo se reparten sus nucleos, salvo los que ocupan las GPU.
        int gpus_nodo = 0;
        MPI_Allreduce(&usa_gpu, &gpus_nodo, 1, MPI_INT, MPI_SUM, nodo);
        int hilos = 1;
        if (!usa_gpu) {
            if (args.hilos > 0) {
                hilos = args.hilos;
            } else {
                const int cpu_nodo = std::max(1, procesos_nodo - gpus_nodo);
                hilos = std::max(1, (omp_get_num_procs() - gpus_nodo) / cpu_nodo);
            }
            omp_set_num_threads(hilos);
        }
        std::vector<int> usa_gpu_todos(static_cast<std::size_t>(procesos)), hilos_todos(static_cast<std::size_t>(procesos));
        MPI_Allgather(&usa_gpu, 1, MPI_INT, usa_gpu_todos.data(), 1, MPI_INT, MPI_COMM_WORLD);
        MPI_Allgather(&hilos, 1, MPI_INT, hilos_todos.data(), 1, MPI_INT, MPI_COMM_WORLD);
        int indice_gpu = 0;  // cuantas GPU hay antes que este proceso (para MC_PESO_GPU)
        for (int k = 0; k < rango; ++k) indice_gpu += usa_gpu_todos[std::size_t(k)];
        int max_hilos = 1;
        for (int k = 0; k < procesos; ++k)
            if (!usa_gpu_todos[std::size_t(k)]) max_hilos = std::max(max_hilos, hilos_todos[std::size_t(k)]);
        metricas.hilos = max_hilos;

        int salida_ok = 1;
        std::string error_salida;
        if (raiz) {
            try {
                preparar_salida(args, c);
            } catch (const std::exception& e) {
                salida_ok = 0;
                error_salida = e.what();
            }
        }
        MPI_Bcast(&salida_ok, 1, MPI_INT, 0, MPI_COMM_WORLD);
        if (!salida_ok) {
            if (raiz) std::cerr << "Error: " << error_salida << '\n';
            if (usa_gpu) gpu_liberar();
            MPI_Comm_free(&nodo);
            MPI_Finalize();
            return 1;
        }

        // ---------------- 2. Calibracion y reparto proporcional ----------------
        MPI_Barrier(MPI_COMM_WORLD);
        const double inicio_simulacion = MPI_Wtime();
        double mi_velocidad = 1.0;  // escenarios por segundo de este proceso
        const char* peso_fijo = std::getenv("MC_PESO_GPU");
        if (peso_fijo) {
            mi_velocidad = usa_gpu ? peso_gpu(peso_fijo, indice_gpu) : 1.0;
        } else if (usa_gpu) {
            // Todos calibran a la vez, como trabajaran despues: la medida incluye la competencia por la CPU.
            // La GPU agranda el lote de prueba hasta tardar ~1 s (o llenar el lote), para que una GPU lenta
            // no retrase a las demas y una rapida mida con suficientes hilos.
            std::vector<int> pasos(static_cast<std::size_t>(lote));
            std::vector<double> factores(2 * static_cast<std::size_t>(lote));
            simular_gpu(0, std::min(lote, 4096), lote, pasos.data(), factores.data());  // calentamiento
            Conteo n = std::min(lote, 8192);
            double segundos = 0;
            for (;;) {
                const double t0 = MPI_Wtime();
                simular_gpu(0, n, lote, pasos.data(), factores.data());
                segundos = std::max(MPI_Wtime() - t0, 1e-9);
                if (segundos >= 0.5 * SEGUNDOS_CALIBRACION_GPU || n >= lote) break;
                const Conteo estimado = Conteo(double(n) * SEGUNDOS_CALIBRACION_GPU / segundos);
                n = std::min<Conteo>(lote, std::max<Conteo>(2 * n, estimado));
            }
            mi_velocidad = double(n) / segundos;
        } else {
            const Conteo n = Conteo(2500) * hilos;
            std::vector<int> pasos(static_cast<std::size_t>(n));
            std::vector<double> factores(2 * static_cast<std::size_t>(n));
            simular_cpu(dg, fecundidad, 0, Conteo(100) * hilos, pasos.data(), factores.data());  // calentamiento
            const double t0 = MPI_Wtime();
            simular_cpu(dg, fecundidad, 0, n, pasos.data(), factores.data());
            mi_velocidad = double(n) / std::max(MPI_Wtime() - t0, 1e-9);
        }
        std::vector<double> velocidad(static_cast<std::size_t>(procesos));
        MPI_Allgather(&mi_velocidad, 1, MPI_DOUBLE, velocidad.data(), 1, MPI_DOUBLE, MPI_COMM_WORLD);
        const std::vector<Conteo> limites = repartir(c.escenarios, velocidad);
        const Conteo inicio = limites[std::size_t(rango)], n_local = limites[std::size_t(rango) + 1] - inicio;
        const double fin_calibracion = MPI_Wtime();

        // ---------------- 3. Bucle Monte Carlo: GPU o CPU segun el proceso ----------------
        std::vector<int> pasos(static_cast<std::size_t>(n_local));
        std::vector<double> factores(2 * static_cast<std::size_t>(n_local));
        if (usa_gpu) simular_gpu(inicio, n_local, lote, pasos.data(), factores.data());
        else simular_cpu(dg, fecundidad, inicio, n_local, pasos.data(), factores.data());
        const double fin_computo = MPI_Wtime();

        // ---------------- 4. Comunicacion: resultados al proceso 0 ----------------
        const std::vector<int> todos_pasos = reunir(pasos, MPI_INT, 1, limites, rango);
        const std::vector<double> todos_factores = reunir(factores, MPI_DOUBLE, 2, limites, rango);
        const double fin_comunicacion = MPI_Wtime();

        const double cpu_local = segundos_cpu_proceso(), memoria_local = memoria_pico_mib();
        const double comunicacion_local = fin_comunicacion - fin_computo, computo_local = fin_computo - fin_calibracion;
        double cpu_total = 0, memoria_max = 0, comunicacion_max = 0;
        std::vector<double> computo(static_cast<std::size_t>(procesos));
        MPI_Reduce(&cpu_local, &cpu_total, 1, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
        MPI_Reduce(&memoria_local, &memoria_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
        MPI_Reduce(&comunicacion_local, &comunicacion_max, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
        MPI_Gather(&computo_local, 1, MPI_DOUBLE, computo.data(), 1, MPI_DOUBLE, 0, MPI_COMM_WORLD);
        const std::vector<std::string> equipos = reunir_textos(equipo, LARGO_EQUIPO, procesos);
        const std::vector<std::string> gpus = reunir_textos(nombre_gpu, LARGO_NOMBRE, procesos);
        if (usa_gpu && !raiz) gpu_liberar();

        // ---------------- 5. Escritura ordenada (proceso 0) ----------------
        if (raiz) {
            // Trayectoria del escenario 1 (r = 0) con el horizonte completo: en la GPU si el proceso 0
            // tiene una, y si no en la CPU con el mismo nucleo.
            std::vector<FilaTraza> filas(std::size_t(c.horizonte));
            int paso_traza = 0;
            if (usa_gpu) {
                exigir_gpu(gpu_trayectoria(0, filas.data(), &paso_traza));
                gpu_liberar();
            } else {
                double ff = 0, fm = 0;
                paso_traza = mc_simular_escenario(dg, fecundidad.data(), 0, &ff, &fm, filas.data());
            }
            std::ofstream trayectoria_csv(args.salida / "trayectoria_escenario_1.csv");
            exigir(bool(trayectoria_csv), "No se puede escribir salida");
            trayectoria_csv << ENCABEZADO_TRAYECTORIA << std::setprecision(15);
            for (int t = 0; t < c.horizonte; ++t) {
                const FilaTraza& fila = filas[std::size_t(t)];
                exigir(fila.balance == 0, "Balance poblacional inconsistente");
                trayectoria_csv << c.anio_base + t + 1 << ',' << fila.antes << ',' << fila.nacimientos << ','
                                << fila.defunciones << ',' << fila.despues << ',' << fila.menores15 << ','
                                << fila.mayores65 << ',' << fila.lambda << ',' << fila.balance << '\n';
            }
            trayectoria_csv.close();
            exigir(!trayectoria_csv.fail(), "Fallo al terminar escritura");

            const bool macro = hay_incertidumbre_macro(c);
            EscritorEscenarios escritor(args.salida, c);
            for (Conteo r = 0; r < c.escenarios; ++r) {
                ResultadoEscenario e;
                e.primer_paso = todos_pasos[std::size_t(r)];
                if (macro) {
                    e.factor_fecundidad = todos_factores[2 * std::size_t(r)];
                    e.factor_mortalidad = todos_factores[2 * std::size_t(r) + 1];
                }
                escritor.agregar(r, e);
            }
            escritor.cerrar();

            metricas.segundos_simulacion = MPI_Wtime() - inicio_simulacion;
            metricas.segundos_total = MPI_Wtime() - inicio_total;
            metricas.segundos_cpu = cpu_total;
            metricas.memoria_pico_mb = memoria_max;
            metricas.segundos_comunicacion = comunicacion_max;

            // Texto de la version: nodos, GPU usadas (con su parte de los escenarios) y procesos de CPU.
            std::vector<std::string> nodos;
            for (const std::string& e : equipos)
                if (std::find(nodos.begin(), nodos.end(), e) == nodos.end()) nodos.push_back(e);
            auto parte = [&](int k) {
                return 100.0 * double(limites[std::size_t(k) + 1] - limites[std::size_t(k)]) / double(c.escenarios);
            };
            std::ostringstream version;
            version << std::fixed << std::setprecision(1) << "C++17 + MPI + CUDA + OpenMP, " << procesos
                    << (procesos == 1 ? " proceso" : " procesos");
            if (nodos.size() > 1) {
                version << " en " << nodos.size() << " nodos (";
                for (std::size_t i = 0; i < nodos.size(); ++i) version << (i ? ", " : "") << nodos[i];
                version << ")";
            }
            version << ": GPU en ";
            int cuantas_gpu = 0, cpu = 0;
            for (int k = 0; k < procesos; ++k) {
                if (!usa_gpu_todos[std::size_t(k)]) {
                    ++cpu;
                    continue;
                }
                version << (cuantas_gpu++ ? ", " : "") << "el " << k << " (" << gpus[std::size_t(k)]
                        << (nodos.size() > 1 ? " en " + equipos[std::size_t(k)] : std::string()) << ", " << parte(k)
                        << " % de los escenarios)";
            }
            if (cuantas_gpu == 0) version << "ninguno";
            if (cpu > 0) {
                bool mismos_hilos = true;
                int h0 = -1;
                for (int k = 0; k < procesos; ++k)
                    if (!usa_gpu_todos[std::size_t(k)]) {
                        if (h0 < 0) h0 = hilos_todos[std::size_t(k)];
                        mismos_hilos = mismos_hilos && hilos_todos[std::size_t(k)] == h0;
                    }
                version << " y los demas en CPU con ";
                if (mismos_hilos) {
                    version << h0 << " hilos";
                } else {
                    int i = 0;
                    for (int k = 0; k < procesos; ++k)
                        if (!usa_gpu_todos[std::size_t(k)])
                            version << (i++ ? ", " : "") << hilos_todos[std::size_t(k)] << " (proceso " << k << ")";
                    version << " hilos";
                }
            }
            version << ", generador xoroshiro128++.";
            escribir_resultados(args.salida, c, datos.N0, escritor, metricas, version.str(), "mpi_cuda");

            // Reparto y balance: si la calibracion fue buena, todos los procesos terminan a la vez.
            std::cout << std::fixed << std::setprecision(2) << "--- Reparto (" << (peso_fijo ? "MC_PESO_GPU" : "calibracion")
                      << ", " << fin_calibracion - inicio_simulacion << " s) ---\n";
            for (int k = 0; k < procesos; ++k) {
                const std::size_t i = std::size_t(k);
                std::cout << "Proceso " << k << " [" << equipos[i] << "] "
                          << (usa_gpu_todos[i] ? "(GPU " + gpus[i] + ")" : "(CPU, " + std::to_string(hilos_todos[i]) + " hilos)")
                          << ": " << limites[i + 1] - limites[i] << " escenarios (" << parte(k)
                          << " %), velocidad medida " << velocidad[i] << " esc/s, computo " << computo[i] << " s\n";
            }
        }
    } catch (const std::exception& e) {
        std::cerr << "Error (proceso " << rango << ", " << equipo << "): " << e.what() << '\n';
        MPI_Abort(MPI_COMM_WORLD, 1);
    }
    MPI_Comm_free(&nodo);
    MPI_Finalize();
    return 0;
}
