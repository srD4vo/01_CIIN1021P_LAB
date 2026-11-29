# -*- coding: utf-8 -*-
"""
JP_BD_T07_Tiempos_Spark.py  ·  Tema 07, Ejercicio 07 (escalabilidad SQL Server frente a Spark)
Curso CIIN1021P · Base de Datos Avanzadas y Big Data · Datos sintéticos.

Mide en la PC del laboratorio la MISMA consulta que mide el script de SQL Server
(atenciones y minutos por provincia y mes) a 10 mil, 100 mil y 1 millón de atenciones.
Uso en cmd o PowerShell, en la carpeta donde está este archivo:
    py JP_BD_T07_Tiempos_Spark.py            (3 volúmenes, alrededor de 1 minuto)
    py JP_BD_T07_Tiempos_Spark.py --10m      (agrega 10 millones; varios minutos)
Resultado: imprime una fila por volumen y crea tiempos_spark.csv para Power BI.
Solo usa DataFrame y Spark SQL: funciona con Python 3.14 en Windows (los RDD no).
"""
import os, sys
os.environ["PYSPARK_PYTHON"] = sys.executable
from pyspark.sql import SparkSession

spark = (SparkSession.builder.appName("UPN_T07_Tiempos").master("local[*]")   # todos los núcleos de la PC
         .config("spark.sql.session.timeZone", "UTC")
         .config("spark.ui.showConsoleProgress", "false")
         .getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
print("Spark", spark.version, "| núcleos:", spark.sparkContext.defaultParallelism)

# Generador de atenciones sintéticas (NO se modifica; se usa en E03 y en la Sesión 2).
# Usa las MISMAS fórmulas del lote histórico del Tema 06: las filas 1 a 2000 son idénticas
# a las atenciones H26-00001 ... H26-02000 del DW. Todo es determinista: sin azar.
def generar_atenciones(n_total, defectos=False):
    base = spark.range(1, n_total + 1).selectExpr(
        "id AS n",
        "element_at(array(1,1,1,4,4,5,2,2,3,6,7,8,1), CAST(id % 13 + 1 AS INT)) AS est",
        "CAST(id % 7 AS INT) AS ti",
        "element_at(array(1,1,2,3,3,4,4,4,5,5,0), CAST((id * 5) % 11 + 1 AS INT)) AS grupo",
        "date_add(DATE'2026-01-01', CAST((id * 37) % 334 AS INT)) AS fecha0")
    # Campañas de vacunación (datos reales, no errores): muchas atenciones en un solo día.
    base = base.selectExpr("*",
        "CASE WHEN n > 2000 AND n % 997 = 0 THEN 1 WHEN n > 2000 AND n % 1499 = 0 THEN 7 ELSE est END AS est2",
        "CASE WHEN n > 2000 AND n % 997 = 0 THEN DATE'2026-04-25' "
        "     WHEN n > 2000 AND n % 1499 = 0 THEN DATE'2026-08-15' ELSE fecha0 END AS Fecha",
        "CASE WHEN n > 2000 AND (n % 997 = 0 OR n % 1499 = 0) THEN 3 ELSE ti END AS ti2")
    df = base.selectExpr(
        "concat('M26-', lpad(CAST(n AS STRING), 8, '0')) AS CodigoAtencion",
        "concat('PAC-', lpad(CAST((n * 7919) % 400000 + 1 AS STRING), 6, '0')) AS CodigoPaciente",
        "Fecha",
        "concat('EST-', lpad(CAST(est2 AS STRING), 3, '0')) AS CodigoEstablecimiento",
        "element_at(array('CONSULTA','CONSULTA','CONTROL','VACUNACION','CONSULTA','LABORATORIO','CONTROL'), ti2 + 1) AS TipoAtencion",
        "element_at(array('NO REGISTRADO','NINO','ADOLESCENTE','JOVEN','ADULTO','ADULTO MAYOR'), grupo + 1) AS EtapaVida",
        "CAST(10 + (n * 13) % 23 + (est2 * 3) % 7 + element_at(array(4,4,0,-6,4,8,0), ti2 + 1)"
        "     + element_at(array(0,-2,0,0,2,5), grupo + 1) AS INT) AS DuracionMinutos",
        "CAST(Fecha AS TIMESTAMP) + make_interval(0, 0, 0, 0, 8, CAST(n % 600 AS INT), 0) AS FechaRegistro",
        "n")
    if defectos:
        # Defectos típicos de una fuente operacional (solo en filas n > 2000).
        df = df.selectExpr("CodigoAtencion", "CodigoPaciente", "Fecha",
            "CASE WHEN n > 2000 AND n % 2500 = 21 THEN 'EST-099' ELSE CodigoEstablecimiento END AS CodigoEstablecimiento",
            "CASE WHEN n > 2000 AND n % 1250 = 33 THEN NULL "
            "     WHEN n > 2000 AND n % 2000 = 55 THEN 'CONSULTAS' ELSE TipoAtencion END AS TipoAtencion",
            "EtapaVida",
            "CASE WHEN n > 2000 AND n % 1000 = 7 THEN NULL "
            "     WHEN n > 2000 AND n % 1000 = 13 THEN -CAST(n % 9 + 1 AS INT) "
            "     WHEN n > 2000 AND n % 1000 = 17 THEN 999 ELSE DuracionMinutos END AS DuracionMinutos",
            "FechaRegistro", "n")
        duplicados = df.filter("n > 2000 AND n % 500 = 99")                 # mismo registro enviado dos veces
        corregidos = (df.filter("n > 2000 AND n % 800 = 41")                 # reenvío con la duración corregida
                        .selectExpr("CodigoAtencion", "CodigoPaciente", "Fecha", "CodigoEstablecimiento",
                                    "TipoAtencion", "EtapaVida", "DuracionMinutos + 3 AS DuracionMinutos",
                                    "FechaRegistro + INTERVAL 1 DAY AS FechaRegistro", "n"))
        df = df.unionByName(duplicados).unionByName(corregidos)
    return df.drop("n")


# Dimensión de establecimientos (8 filas, la misma del DW del Tema 06).
establecimientos = spark.sql("""
    SELECT * FROM VALUES
      ('EST-001','I-3','TRUJILLO','TRUJILLO'), ('EST-002','I-4','CHEPEN','CHEPEN'),
      ('EST-003','I-2','SANCHEZ CARRION','HUAMACHUCO'), ('EST-004','I-3','TRUJILLO','LA ESPERANZA'),
      ('EST-005','I-1','TRUJILLO','EL PORVENIR'), ('EST-006','I-2','ASCOPE','ASCOPE'),
      ('EST-007','I-3','VIRU','VIRU'), ('EST-008','I-1','PACASMAYO','SAN PEDRO DE LLOC')
    AS t(CodigoEstablecimiento, Categoria, Provincia, Distrito)""")


# Medición de tiempos de Spark: misma consulta que el script de SQL Server.
# Solo usa DataFrame y Spark SQL (no RDD), por eso también funciona en la PC del laboratorio con Python 3.14.
import time, statistics, csv, shutil
from pathlib import Path

CONSULTA = """
    SELECT e.Provincia, MONTH(a.Fecha) AS Mes, COUNT(*) AS Atenciones, SUM(a.DuracionMinutos) AS Minutos
    FROM masiva a INNER JOIN dim_establecimiento e ON e.CodigoEstablecimiento = a.CodigoEstablecimiento
    GROUP BY e.Provincia, MONTH(a.Fecha)
"""

def medir_spark(volumenes=(10_000, 100_000, 1_000_000), repeticiones=3, carpeta="masiva_parquet"):
    establecimientos.createOrReplaceTempView("dim_establecimiento")
    filas_csv = []
    for n in volumenes:
        destino = Path(carpeta) / f"n{n}"
        t0 = time.perf_counter()
        generar_atenciones(n).write.mode("overwrite").parquet(str(destino))    # CARGA: generar y guardar
        carga_ms = (time.perf_counter() - t0) * 1000
        spark.read.parquet(str(destino)).createOrReplaceTempView("masiva")
        spark.sql(CONSULTA).collect()                                         # calentamiento (no se mide)
        tiempos = []
        for _ in range(repeticiones):
            t0 = time.perf_counter()
            resultado = spark.sql(CONSULTA).collect()                         # CONSULTA: leer + agregar
            tiempos.append((time.perf_counter() - t0) * 1000)
        fila = {"Motor": "Spark", "Volumen": n, "CargaMs": round(carga_ms, 1),
                "ConsultaMs": round(statistics.median(tiempos), 1), "Grupos": len(resultado),
                "Atenciones": sum(r.Atenciones for r in resultado), "Minutos": sum(r.Minutos for r in resultado)}
        filas_csv.append(fila)
        print(fila)
    with open("tiempos_spark.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas_csv[0]))
        w.writeheader(); w.writerows(filas_csv)
    shutil.rmtree(carpeta, ignore_errors=True)       # se borran los Parquet temporales
    return filas_csv


if __name__ == "__main__":
    volumenes = [10_000, 100_000, 1_000_000] + ([10_000_000] if "--10m" in sys.argv else [])
    filas = medir_spark(volumenes)
    print("\nVolumen     Carga ms   Consulta ms   Grupos   Atenciones   Minutos")
    for f in filas:
        print(f"{f['Volumen']:>10,} {f['CargaMs']:>10} {f['ConsultaMs']:>13} {f['Grupos']:>8} {f['Atenciones']:>12,} {f['Minutos']:>12,}")
    print("\nControles esperados: 66 grupos; minutos 274,630 · 2,746,011 · 27,459,554 (· 274,595,302 con 10 millones).")
    print("Archivo creado: tiempos_spark.csv")
    spark.stop()
