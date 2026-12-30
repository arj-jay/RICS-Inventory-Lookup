"""Second Sole - main launcher for store tools."""

import tkinter as tk
from tkinter import ttk, messagebox

from rics_inventory import (
    ACCENT,
    DEFAULT_TEXT_SIZE,
    FONT,
    GRID_LINE,
    INK,
    MUTED,
    enable_dpi_awareness,
    install_error_logging,
    log_exception,
)


class SecondSoleApp:
    """Main window that opens each tool inside the same application window."""

    def __init__(self, root):
        self.root = root
        self.current_tool = None
        self.current_holder = None

        self.root.title("Second Sole")
        self.root.geometry("1050x720")
        self.root.minsize(850, 600)
        self.root.configure(bg="#f5f6f3")

        install_error_logging(self.root)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.style = ttk.Style()
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass
        self.style.configure(
            "Sole.TButton",
            font=(FONT, DEFAULT_TEXT_SIZE, "bold"),
            padding=(14, 11),
        )

        self.show_home()

    def clear_window(self):
        for widget in self.root.winfo_children():
            widget.destroy()

    def show_home(self):
        self.current_tool = None
        self.current_holder = None
        self.clear_window()

        page = tk.Frame(self.root, bg="#f5f6f3")
        page.pack(fill="both", expand=True, padx=42, pady=34)

        header = tk.Frame(page, bg="#f5f6f3")
        header.pack(fill="x", pady=(8, 30))

        tk.Label(
            header,
            text="SECOND SOLE",
            font=(FONT, 13, "bold"),
            fg=ACCENT,
            bg="#f5f6f3",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="What would you like to do?",
            font=(FONT, 27, "bold"),
            fg=INK,
            bg="#f5f6f3",
        ).pack(anchor="w", pady=(8, 4))
        tk.Label(
            header,
            text="Store tools and operational insights, all in one place.",
            font=(FONT, 12),
            fg=MUTED,
            bg="#f5f6f3",
        ).pack(anchor="w")

        grid = tk.Frame(page, bg="#f5f6f3")
        grid.pack(fill="both", expand=True)
        grid.columnconfigure((0, 1), weight=1, uniform="tool")
        grid.rowconfigure((0, 1), weight=1, uniform="tool")

        self.add_tool_card(
            grid, 0, 0,
            "Inventory Lookup",
            "Search inventory across stores and check available sizes.",
            enabled=True,
            command=self.open_inventory,
        )
        self.add_tool_card(
            grid, 0, 1,
            "Sales Tracking",
            "Track sales activity and performance.",
        )
        self.add_tool_card(
            grid, 1, 0,
            "Analytics",
            "Explore store performance and trends.",
        )
        self.add_tool_card(
            grid, 1, 1,
            "Low Stock & Reordering",
            "Identify low-stock items and support reordering.",
        )

        footer = tk.Label(
            page,
            text="More tools can be added here as they are developed.",
            font=(FONT, 9),
            fg=MUTED,
            bg="#f5f6f3",
        )
        footer.pack(anchor="w", pady=(18, 0))

    def add_tool_card(self, parent, row, column, title, description,
                      enabled=False, command=None):
        card = tk.Frame(
            parent,
            bg="white",
            highlightbackground=GRID_LINE,
            highlightthickness=1,
            padx=22,
            pady=20,
        )
        card.grid(
            row=row, column=column, sticky="nsew",
            padx=9, pady=9,
        )

        tk.Label(
            card,
            text=title,
            font=(FONT, 16, "bold"),
            fg=INK,
            bg="white",
        ).pack(anchor="w")
        tk.Label(
            card,
            text=description,
            font=(FONT, 10),
            fg=MUTED,
            bg="white",
            justify="left",
            wraplength=350,
        ).pack(anchor="w", pady=(9, 18))

        if enabled:
            ttk.Button(
                card,
                text="Open tool  →",
                style="Sole.TButton",
                command=command,
            ).pack(anchor="w")
        else:
            tk.Label(
                card,
                text="COMING SOON",
                font=(FONT, 9, "bold"),
                fg=MUTED,
                bg="#eef0eb",
                padx=10,
                pady=7,
            ).pack(anchor="w")

    def open_inventory(self):
        """Load the inventory module inside the existing launcher window."""
        import rics_inventory

        self.clear_window()
        holder = tk.Frame(self.root, bg="#f5f6f3")
        holder.pack(fill="both", expand=True)
        self.current_holder = holder

        try:
            self.current_tool = rics_inventory.launch(
                self.root,
                holder,
                self.show_home,
            )
            if self.current_tool is None:
                self.show_home()
        except Exception as error:
            log_exception(type(error), error, error.__traceback__)
            self.current_tool = None
            self.current_holder = None
            self.clear_window()
            messagebox.showerror(
                "Inventory Lookup",
                "The inventory tool could not be opened.\n\n"
                f"Error: {error}\n\n"
                "Check sole_error.log for more details.",
                parent=self.root,
            )
            self.show_home()

    def close(self):
        if self.current_tool is not None:
            try:
                self.current_tool.shutdown()
            except Exception as error:
                log_exception(type(error), error, error.__traceback__)
        self.root.destroy()


def main():
    enable_dpi_awareness()
    root = tk.Tk()
    SecondSoleApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
