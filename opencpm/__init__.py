"""openCPM: a calendar-aware critical path method engine with the scheduling rules of
Primavera P6 and Microsoft Project.

    opencpm.p6    the P6 engine (forward and backward pass, float, constraints, progress)
    opencpm.msp   the Microsoft Project engine
    opencpm.core  what both share: result and link types, comparison with stored values, the
                  DCMA 12 Critical Path Test
    opencpm.worktime  working-time arithmetic on a calendar
    opencpm.xer   a .xer file in, the engine's dates out
    opencpm.paths, drag, redundant, halfstep, montecarlo   analyses on a computed schedule
    opencpm.pmxml Primavera P6 XML as the tables a .xer has
    opencpm.model the native document: objects with a UUID of their own, the engine's input derived from it
    opencpm.store, ops, translate   the document at rest, edited by logged operations, in and out of .xer
    opencpm.ops_progress, ops_structure   the operations for progress, constraints, WBS and calendars
    opencpm.lineage, library   compare two states by identity; shared calendars adopted by id and version
    opencpm.translate_csv   the document in and out of two CSV tables
    opencpm.translate_mspdi   the document written as MSPDI, the XML Microsoft Project opens
    opencpm.csvin activities and relationships from CSV

Pure Python, standard library only: it also runs in a browser under Pyodide.
"""

__version__ = "0.12.0"
