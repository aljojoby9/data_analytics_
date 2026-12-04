# Superstore Profit Review

You have been handed four years of transaction data from a US retail company that sells furniture, office supplies, and technology. Leadership believes the business is healthy because sales keep climbing. The board is not convinced. Your job is to find out where the money is actually going, and to prove it with numbers and charts.

Sales growth is not the same as profit growth. Some products and some regions quietly destroy value while the top line still looks strong. Your analysis has to show where profit leaks, which decisions cause the leak, and what leadership should change.

Work in Python with pandas and matplotlib inside `assignment.ipynb`. The dataset is in `data/superstore.csv`. Each task in the notebook tells you what to produce in plain language, and the empty cell underneath is where your code goes. Produce the charts, then write a short findings memo at the end.

**The dataset**

`data/superstore.csv` holds 9,994 order line items and 21 columns covering orders from 2015 to 2018.

Each row is one product on one order. The columns you will use most:

| Column | Meaning |
| --- | --- |
| `Order Date`, `Ship Date` | Dates stored as text, format `%m/%d/%Y` |
| `Ship Mode` | Delivery class chosen by the customer |
| `Segment` | Consumer, Corporate, or Home Office |
| `Region` | East, West, Central, South |
| `Category`, `Sub-Category` | Product hierarchy |
| `Sales` | Revenue for the line in USD |
| `Quantity` | Units sold |
| `Discount` | Fraction off list price, from 0 to 0.8 |
| `Profit` | Profit for the line, can be negative |

A small number of rows are missing `Postal Code`. Nothing else is missing. Do not drop those rows, the rest of the row is valid.

**Setup**

Create and activate a virtual environment, then install the dependencies.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On Windows, activate with `.venv\Scripts\activate`.

Then open the notebook.

```bash
jupyter lab assignment.ipynb
```

The notebook's first code cell sets up the paths and loads the libraries. Run it before anything else.

**What is expected**

Leadership will not read your code. They will read your numbers and look at your charts. The notebook holds the full task list: data preparation, headline numbers, category and sub-category performance, discount impact, regional performance, the monthly trend, shipping, and customer concentration. Read each task, write the code in the cell below it, and run the cell. Later tasks depend on the data frame you build in the first one, so work top to bottom. You also produce six charts, saved as PNG files in `figures/`.

**The findings memo**

Finish with a short memo in `memo.md`, no longer than one page. It must open with the single most important number you found and close with three specific actions leadership can take next quarter. Every claim in it has to trace back to a number your code produced. Vague advice like "improve efficiency" will be marked wrong. Name the category, the region, and the discount threshold.

**How this is judged**

Correctness first. If your totals do not match the dataset, the rest does not count. Then judgment. A good submission does not just list tables, it explains why one category bleeds margin, why one region underperforms, and how a discount cap would change total profit. Charts must support the argument rather than decorate it. The memo is where strong students separate themselves. Make a claim, back it with a number, recommend an action.

**Files in this project**

```
pandas/
  assignment.ipynb     your work, fill in each cell
  requirements.txt     dependencies
  data/superstore.csv  the dataset, do not edit it
  figures/             your charts go here
  memo.md              your findings, you write this
```
