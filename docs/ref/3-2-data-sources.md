# Data sources

The files DineSafeViz loads: their columns, their values, and their quirks. Counts are from the October 14, 2026 files.

Toronto Public Health publishes the data as [DineSafe on Toronto Open Data](https://open.toronto.ca/dataset/dinesafe/). The pipeline finds the files through the portal's CKAN API, in the `dinesafe` package.

| | Recent | Historical |
| --- | --- | --- |
| File | `Dinesafe.csv` | `Dinesafe Historical Data`, a ZIP of 23 yearly CSVs |
| Covers | November 10, 2023 to the last business day | 2001 to December 29, 2023 |
| Updated | About once per business day | Rarely. Last on July 6, 2026 |
| Rows | 121,606 | 395,626 |
| Columns | New format | Old format |

In both, one row is one infraction. An inspection with no infractions is one row with those fields empty.

```mermaid
gantt
    dateFormat YYYY-MM-DD
    axisFormat %Y
    section Historical
    Yearly CSVs, 2001 to 2023 :2001-01-01, 2023-12-29
    section Recent
    Dinesafe.csv :active, 2023-11-10, 2026-10-13
```

The files overlap from November 10 to December 29, 2023. DineSafeViz keeps the recent rows for those days.

<!-- prettier-ignore -->
> [!WARNING]
> Don't use `Dinesafe™.csv`. Only the `™` in its name differs, but it's an old copy that stopped updating on July 8, 2026.

The package also has JSON and XML copies, which DineSafeViz doesn't use.

## Recent file

- UTF-8, with no byte order mark. Dates are `YYYY-MM-DD`.
- A missing value is the word `None` in most columns, and empty in `OutcomeDate` and `amountFined`. The pipeline treats both as null.

### Recent columns

| Column | Description | Observed values and notes |
| --- | --- | --- |
| `_id` | Row number in the Open Data table. | 1 to 121,606, no gaps. Not stable across publishes. |
| `unique_id` | Unique ID for the row. | 32-character hex string. Unique in every row. |
| `estId` | Establishment ID. | 18-character Salesforce-style ID, such as `001Vo000013QjdPIAS` (110,664 rows), or a legacy numeric ID equal to `oldEstId` (10,942 rows). |
| `oldEstId` | Legacy numeric establishment ID. | `None` in 5,521 rows. |
| `estName` | Establishment name. | |
| `address` | Address of the establishment. | `<street> <unit or None> <postal code or None>`. See [Addresses](#quirks-in-the-recent-data). |
| `inspectionStatus` | Result of the inspection. | `Pass` (101,599), `Conditional Pass` (19,480), `Closed` (525), `Temporarily Not Operating` (2). |
| `phone` | Establishment phone number. | `None` in the 10,942 rows with a numeric `estId`. |
| `inspectionDate` | Date of the inspection. | November 10, 2023 to October 13, 2026. |
| `observation` | Summary sentence for the inspection. | One of five fixed sentences, determined by `inspectionStatus`. |
| `typeDesc` | Specific infraction. The portal says category. | For example, `FAIL TO ENSURE EQUIPMENT SURFACE SANITIZED AS NECESSARY - SEC. 22`. `None` for clean inspections. |
| `deficiencyDesc` | Infraction category. The portal says details. | 37 distinct values, including `None`. See [Categories](#quirks-in-the-recent-data). |
| `severity` | Severity of the infraction. | `None` (44,816), `M - Minor` (43,940), `S - Significant` (23,980), `NA` (5,478), `C - Crucial` (3,392). |
| `OutcomeDate` | Date of the prosecution outcome. | Empty unless there's an outcome (250 rows). |
| `OutcomeDesc` | Prosecution outcome. | `None` (121,155), `Pending` (201), `Conviction - Fined` (161), `Conviction: Fined` (76), `Cancelled` (8), `Charges Withdrawn` (4), `Charges Quashed` (1). |
| `amountFined` | Dollar amount of the fine. | Empty unless there's an outcome (249 rows). Can be `0`. |
| `latitude` | Latitude of the establishment. | Always present. |
| `longitude` | Longitude of the establishment. | Always present. |

### Quirks in the recent data

- **Swapped descriptions.** The portal describes `typeDesc` as the category and `deficiencyDesc` as the details. It's the other way around.
- **No stable order.** `_id` and the row order change from one publish to the next. New rows can be at the end, or anywhere.
- **Backfill.** A publish can add inspections from as far back as November 2023.
- **Duplicates.** 3,996 rows repeat an inspection under the restaurant's old numeric ID. The new row's `oldEstId` points to the old one. The pipeline [drops the old copy](3-4-data-mapping.md#remove-duplicates).
- **Status isn't the worst severity.** It covers the whole inspection. 14,100 `Pass` rows have an `S - Significant` infraction.
- **Categories.** `deficiencyDesc` uses two lists, which overlap from November 5 to 7, 2025:
  - before, 23 categories like `5C. Proper maintenance / washing of rooms (including washrooms)`
  - after, 9 categories like `05. MAINTENANCE / SANITATION OF NON-FOOD CONTACT SURFACES / EQUIPMENT`
- **Addresses.** A missing unit or postal code is the word `None`, such as `102 Fort York Blvd None None`. 16 rows have a cut-off postal code, such as `361 SPADINA AVE None M5T 23`.
- **Spelling.** `Conviction - Fined` and `Conviction: Fined` mean the same. Recent rows use `NA` where historical rows use `NA - Not Applicable`.

<details>
<summary>Sample rows</summary>

```csv
_id,unique_id,estId,oldEstId,estName,address,inspectionStatus,phone,inspectionDate,observation,typeDesc,deficiencyDesc,severity,OutcomeDate,OutcomeDesc,amountFined,latitude,longitude
1,0e2432862e567ea16f7020ed88c7776c,001Vo000013QjdPIAS,10752656,# HASHTAG INDIA RESTAURANT,1871 O'Connor Dr None M4A 1X1,Pass,4167522786,2026-04-21,One or more minor infractions were observed under the Food Premises Regulation during an inspection.,FAIL TO ENSURE EQUIPMENT SURFACE SANITIZED AS NECESSARY - SEC. 22,05. MAINTENANCE / SANITATION OF NON-FOOD CONTACT SURFACES / EQUIPMENT,M - Minor,,None,,43.72198563,-79.30349182
2,d50fd4c7bd6e8104f4edc5f5095b6027,001Vo000013QjdPIAS,10752656,# HASHTAG INDIA RESTAURANT,1871 O'Connor Dr None M4A 1X1,Pass,4167522786,2026-04-21,One or more minor infractions were observed under the Food Premises Regulation during an inspection.,FOOD PREMISE NOT MAINTAINED TO KEEP FOOD-HANDLING ROOM FREE FROM EQUIPMENT NOT REGULARLY USED - SEC. 7(1)(F),05. MAINTENANCE / SANITATION OF NON-FOOD CONTACT SURFACES / EQUIPMENT,M - Minor,,None,,43.72198563,-79.30349182
```

</details>

## Historical files

- One folder with `dinesafe_hist_2001.csv` to `dinesafe_hist_2023.csv`.
- A missing value is empty, never `None`.
- Rows aren't sorted by date.

The files don't all have the same format:

| File | Encoding | Date format | Quoting | Header quirk |
| --- | --- | --- | --- | --- |
| 2001 to 2019 | UTF-8, no BOM (ASCII only) | `YYYY-MM-DD` | Every value | None |
| 2020, 2021 | UTF-8, no BOM (ASCII only) | `YYYY-MM-DD` | Every value | First column is `Rec #"` |
| 2022 | UTF-8, no BOM | `YYYY-MM-DD` | Every value | First column is `Rec #"` |
| `dinesafe_hist_2023.csv` | Windows-1252 (cp1252), for example `PÈRE` | `MM/DD/YYYY` | Only as needed | None |

### Historical columns

| # | Column | Observed values and notes |
| --- | --- | --- |
| 1 | `Rec #` | Row number. Restarts in each file. Not imported. |
| 2 | `Establishment ID` | Numeric. Same numbering as `oldEstId` in the recent data. |
| 3 | `Inspection ID` | Numeric. Groups the rows of one inspection. No equivalent in the recent data. |
| 4 | `Establishment Name` | |
| 5 | `Establishment Type` | 58 types, such as `Restaurant`, `Food Take Out`, and `Supermarket`. No equivalent in the recent data. |
| 6 | `Establishment Address` | Street only, such as `99 CARLTON ST`. No postal code. |
| 7 | `Latitude` | Always present. |
| 8 | `Longitude` | Always present. |
| 9 | `Establishment Status` | Result of the inspection: `Pass` (394,157) or `Conditional Pass` (1,469). The portal also lists `Closed`, but no row has it. |
| 10 | `Min. Inspections Per Year` | `2` (237,068), `3` (122,191), `1` (36,330), or the letter `O` (37 rows, all in 2023). |
| 11 | `Infraction Details` | Specific infraction. Empty for clean inspections. No category column. |
| 12 | `Inspection Date` | See the date format in the file table. |
| 13 | `Severity` | Empty (151,156), `M - Minor` (133,456), `S - Significant` (86,878), `NA - Not Applicable` (13,151), `C - Crucial` (10,985). |
| 14 | `Action` | Most common: `Notice to Comply` (186,568), empty (151,156), `Corrected During Inspection` (54,418), `Ticket` (2,434), `Summons` (550). No equivalent in the recent data. |
| 15 | `Outcome` | Empty in 392,719 rows. Most common: `Conviction - Fined` (1,621), `Pending` (773), `Charges Withdrawn` (284), `Cancelled` (119). 12 distinct values. |
| 16 | `Amount Fined` | Dollars, such as `60`, `62.5`, or `120`. Can be `0`. |

### Quirks in the historical data

- **No closures.** No row has the status `Closed`, so closure counts start in November 2023.
- **2023 overlap.** 4,791 of the 37,836 rows in the 2023 file are also covered by the recent file, and are dropped.
- **Letters for numbers.** 37 rows in 2023 have the letter `O` in `Min. Inspections Per Year`.
- **Different columns.** Only the historical files have the inspection ID, establishment type, action and minimum inspections. Only the recent file has the infraction category, outcome date and postal code.

<details>
<summary>Sample rows</summary>

```csv
"Rec #","Establishment ID","Inspection ID","Establishment Name","Establishment Type","Establishment Address","Latitude","Longitude","Establishment Status","Min. Inspections Per Year","Infraction Details","Inspection Date","Severity","Action","Outcome","Amount Fined"
"1","9008018","103913052","'K' STORE","Food Store (Convenience/Variety)","99 CARLTON ST","43.66205","-79.37747","Pass","1","","2017-02-14","","","",""
"2","9008018","104078913","'K' STORE","Food Store (Convenience/Variety)","99 CARLTON ST","43.66205","-79.37747","Pass","1","FAIL TO PROVIDE THERMOMETER IN STORAGE COMPARTMENT O. REG  562/90 SEC. 21","2017-10-24","S - Significant","Corrected During Inspection","",""
"3","10500438","104102644","1 PLUS 1 PIZZA","Food Take Out","361 OAKWOOD AVE","43.68725","-79.43842","Pass","2","","2017-12-05","","","",""
"4","10500438","103895923","1 PLUS 1 PIZZA","Food Take Out","361 OAKWOOD AVE","43.68725","-79.43842","Pass","2","","2017-01-20","","","",""
```

</details>
