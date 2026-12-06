"""Energy360 Sentinel — energy-waste detection engine."""
import os as _os

# OpenMP oversubscription makes the gradient-boosting fit 20× slower inside a web server
# on many-core laptops; a few threads is the fastest setting for 8 760 rows.
_os.environ.setdefault("OMP_NUM_THREADS", str(min(4, _os.cpu_count() or 1)))
