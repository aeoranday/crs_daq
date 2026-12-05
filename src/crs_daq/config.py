
from dynaconf import Dynaconf

settings = Dynaconf(
    envvar_prefix="CRSDAQ",
    settings_files=['configs/RUN_CONFIG.json'],
)

# `envvar_prefix` = export envvars with `export DYNACONF_FOO=bar`.
# `settings_files` = Load these files in the order.
