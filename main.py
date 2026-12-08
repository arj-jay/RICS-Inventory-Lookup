import os
import sqlite3
import pymupdf
import pandas as pd

print("================================")
print("     RICS AUTOMATION SYSTEM")
print("================================")

# Project folders
base_folder = os.path.dirname(os.path.abspath(__file__))

input_folder = os.path.join(base_folder, "input_pdfs")
database_folder = os.path.join(base_folder, "database")
output_folder = os.path.join(base_folder, "output")

# Check folders
for folder in [input_folder, database_folder, output_folder]:
    os.makedirs(folder, exist_ok=True)

print("\nProject folders successfully configured!")
print("PDF Input:", input_folder)
print("Database:", database_folder)
print("Output:", output_folder)

print("\nRICS automation environment ready!")