"""openCPM: a calendar-aware critical path method engine with the scheduling rules of
Primavera P6 and Microsoft Project.

    opencpm.p6    the P6 engine (forward and backward pass, float, constraints, progress)
    opencpm.msp   the Microsoft Project engine
    opencpm.core  what both share: result and link types, comparison with stored values, the
                  DCMA 12 Critical Path Test
    opencpm.worktime  working-time arithmetic on a calendar
    opencpm.xer   a .xer file in, the engine's dates out

Pure Python, standard library only: it also runs in a browser under Pyodide.
"""

__version__ = "0.2.0"
