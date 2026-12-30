
# RICS Inventory Lookup

**A Python-based retail inventory application designed to streamline inventory visibility, product searches, and operational efficiency across multiple store locations.**

RICS Inventory Lookup is part of a broader desktop application developed for Second Sole. Built with Python, Tkinter, and SQLite, the project connects to structured RICS inventory data and presents product information through an interactive interface.

The application is designed around a modular architecture, allowing additional tools for sales tracking, business analytics, and inventory management to be incorporated over time.

## Features

### Inventory Lookup

- **Product Search:** Search inventory using supplier codes, brands, and product descriptions.
- **Flexible Filtering:** Narrow results by product type, brand, store, and other inventory attributes.
- **Inventory Visualization:** View available stock organized by product, color, size, and width.
- **Multi-Location Inventory:** Access stock information across multiple store locations.
- **Stock Monitoring:** View stock availability and identify inventory gaps.
- **Automatic Refresh:** Refresh inventory data as the underlying RICS database is updated.
- **Customizable Interface:** Adjust text sizes and review product classification information.

### Second Sole Application

The application uses a central launcher to organize its tools into a single desktop interface.

Planned modules include:

- Sales Tracking
- Business Analytics
- Low Stock & Reordering

These modules will be developed and integrated independently as the project expands.

## Technologies

| Technology | Application |
|---|---|
| Python | Core application development |
| Tkinter | Desktop graphical user interface |
| SQLite | Inventory database integration |
| Git / GitHub | Version control and project management |

## Application Preview

Screenshots and demonstrations of the application will be added here.

## Download

**Latest Published Release: v1.0.0**

[Download RICS Inventory Lookup](https://github.com/arj-jay/RICS-Inventory-Lookup/releases/tag/RICS_Inventory_Lookup_v1.0.0)

Windows executable distributions are available through GitHub Releases.

**Note:** The application requires a compatible SQLite inventory database. A production RICS database is not included in this repository. Database configuration may be required when running the application on another computer.

## Getting Started

### Prerequisites

- Python 3.x
- A compatible SQLite inventory database
- Tkinter (included with most standard Python installations)

### Running from Source

1. Clone the repository:

   ```bash
   git clone https://github.com/arj-jay/RICS-Inventory-Lookup.git
   ```

2. Navigate to the project directory:

   ```bash
   cd RICS-Inventory-Lookup
   ```

3. Ensure the required inventory database is available.

4. Launch the application:

   ```bash
   python sole.py
   ```

The Second Sole launcher provides access to the available application modules. Select **Inventory Lookup** to open the inventory interface.

## Project Structure

```text
RICS-Inventory-Lookup/
│
├── sole.py                 # Main application launcher
├── rics_inventory.py      # Inventory Lookup module
├── inventory_app.py       # Original standalone inventory application
├── main.py                # RICS automation development
├── rics_sync.py           # RICS synchronization development
│
├── README.md
├── LICENSE
└── .gitignore
```

Additional modules and supporting files will be incorporated as development progresses.

## Development Roadmap

The project is being developed incrementally, with the goal of building a centralized retail operations application.

Develop the Inventory Lookup application.

Integrate Inventory Lookup into the Second Sole launcher.

Establish a modular application structure.

Develop Sales Tracking and transaction reporting.

Implement business analytics and performance dashboards.

Develop low-stock identification and reorder recommendations.

Expand RICS data automation and reporting.

Improve application deployment and database configuration.

## About

RICS Inventory Lookup is an independent software development project focused on applying programming, database management, and data analysis to practical retail operations.

The project combines software development and operational problem-solving to explore how technology can improve inventory visibility, streamline workflows, and support better business decisions.

Developer: Arjun Jayaraman

Repository: RICS-Inventory-Lookup

Published Release: v1.0.0
