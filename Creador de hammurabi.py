import pandas as pd
import os
import unicodedata

UUAA = "kdod"

# ---------------------------------------------------------
# Utilidad: normaliza texto
# ---------------------------------------------------------
def normalize(text):
    if text is None:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.strip().lower()

# ---------------------------------------------------------
# Detecta diccionario_*.csv
# ---------------------------------------------------------
csv_files = [
    f for f in os.listdir(".")
    if f.startswith("diccionario_") and f.endswith(".csv")
]

if len(csv_files) != 1:
    raise RuntimeError(f"Debe existir un único diccionario_*.csv. Encontrados: {csv_files}")

csv_path = csv_files[0]
table_name = csv_path.replace("diccionario_", "").replace(".csv", "")

print(f"📂 Diccionario detectado: {csv_path}")
print(f"📌 Tabla: {table_name}")

# ---------------------------------------------------------
# Lee CSV
# ---------------------------------------------------------
df = pd.read_csv(csv_path, sep=";", encoding="utf-8", engine="python")

# Normaliza headers
df.columns = [normalize(c) for c in df.columns]

# ---------------------------------------------------------
# Mapeo de columnas reales
# ---------------------------------------------------------
def require(col):
    if col not in df.columns:
        raise RuntimeError(f"❌ Falta la columna requerida: '{col}'")
    return col

COL_FIELD = require("naming ada")
COL_FORMAT = require("formato")
COL_KEY = require("llave")
COL_MANDATORY = require("obligatorio")

# ---------------------------------------------------------
# Extrae reglas
# ---------------------------------------------------------
keys = df[df[COL_KEY].str.upper() == "S"][COL_FIELD].tolist()
mandatory = df[df[COL_MANDATORY].str.upper() == "S"][COL_FIELD].tolist()

formats = {}
for _, row in df.iterrows():
    fmt = str(row[COL_FORMAT]).lower()
    if "yyyy" in fmt:
        formats[row[COL_FIELD]] = "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"

# ---------------------------------------------------------
# Genera Hammurabi STAGING
# ---------------------------------------------------------
def generate_staging(table, keys, mandatory, formats):
    rules = []

    rules.append(f'''    {{
      class = "com.datio.hammurabi.rules.completeness.CompletenessRule"
      config {{
        id = "CO_MVP_{table}_2.1_001"
        acceptanceMin = 100.0
        minThreshold = 100.0
        targetThreshold = 100.0
        isCritical = true
        withRefusals = false
      }}
    }}''')

    if keys:
        cols = ",\n          ".join(f"\"{k}\"" for k in keys)
        rules.append(f'''    {{
      class = "com.datio.hammurabi.rules.consistence.DuplicateRule"
      config {{
        id = "CO_MVP_{table}_4.2_001"
        columns = [
          {cols}
        ]
        isCritical = true
        acceptanceMin = 100
        withRefusals = false
      }}
    }}''')

    idx = 1
    for col in mandatory:
        rules.append(f'''    {{
      class = "com.datio.hammurabi.rules.validity.NotNullValidationRule"
      config {{
        id = "CO_MVP_{table}_3.1_{idx:03d}"
        column = "{col}"
        treatEmptyValuesAsNulls = true
        isCritical = true
        acceptanceMin = 100
        withRefusals = true
      }}
    }}''')
        idx += 1

    fidx = 1
    for col, regex in formats.items():
        rules.append(f'''    {{
      class = "com.datio.hammurabi.rules.validity.FormatValidationRule"
      config {{
        id = "CO_MVP_{table}_3.2_{fidx:03d}"
        column = "{col}"
        format = "{regex}"
        acceptanceMin = 100
        isCritical = true
        withRefusals = true
      }}
    }}''')
        fidx += 1

    rules_block = ",\n".join(rules)

    return f'''hammurabi {{
  dataFrameInfo {{
    cutoffDate = ${{CUTOFF_DATE}}
    frequencyRuleExecution = "daily"
    physicalTargetName = "{table}"
    uuaa = "{UUAA}"
  }}
  input {{
    paths = [
      "/in/staging/datax/{UUAA}/data/{table}/"
    ]
    schema.path = ${{ARTIFACTORY_UNIQUE_CACHE}}"/artifactory/"${{SCHEMAS_REPOSITORY}}"/schemas/"${{COUNTRY}}"/{UUAA}/master/{table}/latest/{table}.output.schema"
    type = "parquet"
  }}
  rules = [
{rules_block}
  ]
}}'''

# ---------------------------------------------------------
# Genera Hammurabi MASTER
# ---------------------------------------------------------
def generate_master(table):
    return f'''hammurabi {{
  input {{
    type = "table"
    tables = ["co_master.{table}"]
    options {{
      overrideSchema = true
      includeMetadataAndDeleted = true
    }}
  }}
  dataFrameInfo {{
    cutoffDate = ${{CUTOFF_DATE}}
    frequencyRuleExecution="daily"
    physicalTargetName = "{table}"
    subset = "g_entific_id='${{COUNTRY}}' and gf_cutoff_date='${{CUTOFF_DATE}}'"
    uuaa = "{UUAA}"
  }}
  rules = [
    {{
      class = "com.datio.hammurabi.rules.completeness.ConditionalPerimeterCompletenessRule"
      config {{
        dataValuesSubset = "g_entific_id='${{COUNTRY}}' and gf_cutoff_date='${{CUTOFF_DATE}}'"
        dataValues {{
          type = "parquet"
          paths = [
            "/in/staging/datax/{UUAA}/data/{table}"
          ]
          schema.path =${{ARTIFACTORY_UNIQUE_CACHE}}"/artifactory/"${{SCHEMAS_REPOSITORY}}"/schemas/"${{COUNTRY}}"/{UUAA}/master/{table}/latest/{table}.output.schema"
          options {{
            overrideSchema = true
            includeMetadataAndDeleted = true
          }}
        }}
        acceptanceMin = 100
        isCritical = true
        withRefusals = false
        id = "CO_MVP_{table}_2.3_001"
      }}
    }}
  ]
}}'''

# ---------------------------------------------------------
# Escritura de archivos
# ---------------------------------------------------------
with open(f"{table_name}_staging.conf", "w", encoding="utf-8") as f:
    f.write(generate_staging(table_name, keys, mandatory, formats))

with open(f"{table_name}m.conf", "w", encoding="utf-8") as f:
    f.write(generate_master(table_name))

print("✅ Generación completada:")
print(f" - {table_name}_staging.conf")
print(f" - {table_name}m.conf")
