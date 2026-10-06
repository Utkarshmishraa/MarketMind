for i in 0 1 2; do echo "== w$i"; diff -rq /tmp/N/base/mia /tmp/N/w$i/mia -x __pycache__ -x '*.pyc' -x '.pytest_cache' | head; done
