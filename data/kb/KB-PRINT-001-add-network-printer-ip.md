---
id: KB-PRINT-001
title: How to Add a Network Printer Using an IP Address in Windows 11
category: End User Support
subcategory: Printer Setup
content_type: how_to
status: approved
audience: Wiley Employees
supported_systems:
  - Windows 11
source_type: confluence
---

# How to Add a Network Printer Using an IP Address in Windows 11

## Procedure

### Step 1: Open Printer Settings

1. Click **Start** and open **Settings**.
2. Navigate to **Bluetooth & devices**.
3. Select **Printers & scanners**.

### Step 2: Start Manual Printer Addition

1. Click **Add device**.
2. Allow Windows to search for available printers.
3. If the printer is not found, select **Add manually**.

### Step 3: Add the Printer Using its IP Address

1. Select **Add a printer using a TCP/IP address or hostname**.
2. Click **Next**.
3. Under **Device type**, select **TCP/IP Device**.
4. Enter the printer's IP address in **Hostname or IP address**.
5. Ensure **Query the printer and automatically select the driver** is unchecked.
6. Click **Next**.

Windows will attempt to create a TCP/IP port using the provided IP address.

### Step 4: Select the Printer Driver

1. When prompted to install the printer driver, select:
   - **Manufacturer:** Zebra
   - **Printer:** Zebra ZXP Series Network Card Printer
2. Click **Next**.

### Step 5: Complete Printer Setup

1. Enter a printer name (include the location).
2. Click **Next**.
3. Click **Finish**.

## Verification

Ask the user to verify connectivity.
