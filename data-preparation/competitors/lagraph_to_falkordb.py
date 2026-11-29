#!/usr/bin/env python3
"""Export prepared LAGraph matrices to official FalkorDB bulk-loader CSV."""
from lagraph_io import run

if __name__ == '__main__':
    run('falkordb')
