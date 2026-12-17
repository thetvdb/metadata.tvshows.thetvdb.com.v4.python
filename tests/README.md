# Unit tests

Kodi's calls (find, NfoUrl, getdetails, getepisodelist, getepisodedetails, getartwork) run
against stand-ins for Kodi's python modules and for TheTVDB's API (`kodi_stubs.py`), without
Kodi or the network:

    python -m unittest discover -s tests -t tests
