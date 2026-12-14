import os
from rpt_config import validate_file_path
import pandas as pd
import subprocess
from io import StringIO
import pypdf
from rpt_config import validate_date
import logging
import hashlib

def get_db(config):
    if config["accdb_over_xlsx"].get_value():
        logging.info(f"Using {config['accdb_path'].get_value()} file as database")
        db_path = validate_file_path(config["accdb_path"].get_value(), "accdb_path")
        import_method = access2pd
    else:
        logging.info(f"Using {config['xlsx_path'].get_value()} file as database")
        db_path = validate_file_path(config["xlsx_path"].get_value(), "xlsx_path")
        import_method = xlsx2pd
    
    db_data = DbData(
        db_path = db_path,
        column_names = {k: v.get_value() for k, v in config.items() if k.startswith("colonne_")},
        import_method = import_method
    )

    return db_data

def access2pd(db_path, column_names, table_name="T_Contrats"):

    if os.name == "posix":
        raw = subprocess.check_output(
            ["mdb-export", db_path, table_name]
        )

        text = raw.decode("utf-8", errors="replace")  #OLE columns are not decoded properly
        df = pd.read_csv(StringIO(text))

        raw_div = subprocess.check_output(["mdb-export", db_path, "T_Divisions"])
        df_div = pd.read_csv(StringIO(raw_div.decode("utf-8", errors="replace")))

        df = df.merge(
            df_div[["NUMDIV", "MAILCONT"]],
            left_on="Division",
            right_on="NUMDIV",
            how="left"
        )

        df = df[[
            "Nom",
            "Prenom",
            "RegistreNational",
            "EMail",
            "DateIn",
            "DateOut",
            "Id",
            "Division",
            "Iban",
            "TRI1",
            "MAILCONT"
            ]]
        
    elif os.name == "nt":
        import pyodbc

        conn = pyodbc.connect(
            r"DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};"
            rf"DBQ={db_path};"
        )

        query = f"""
            SELECT
                c.Nom,
                c.Prenom,
                c.RegistreNational,
                c.EMail,
                c.DateIn,
                c.DateOut,
                c.Id,
                c.Division,
                c.Iban,
                c.TRI1,
                d.MAILCONT
            FROM [{table_name}] AS c
            LEFT JOIN T_Divisions AS d
                ON c.Division = d.NUMDIV
            """

        try:
            df = pd.read_sql(query, conn)
        except Exception as e:

            conn.rollback()
            logging.debug(e)
            logging.exception("Could not execute query to access database")
            raise

        finally:
            conn.close()

    df.rename(columns={"Iban":"A1"}, inplace=True)
    df["Barcode"] = "C" + df["Id"].astype(str) + df["Division"].astype(str)
    df["DateIn"] = pd.to_datetime(df["DateIn"], errors="coerce", format="%m/%d/%y %H:%M:%S",)
    df["DateOut"] = pd.to_datetime(df["DateOut"], errors="coerce", format="%m/%d/%y %H:%M:%S",)
    df = df[["Id", "Nom", "Prenom", "RegistreNational", "EMail", "DateIn", "DateOut", "Barcode", "A1", "MAILCONT", "Division"]].sort_values("DateIn", ascending=False)
    df["DateIn"] = df["DateIn"].dt.strftime("%d/%m/%Y")
    df["DateOut"] = df["DateOut"].dt.strftime("%d/%m/%Y")
    df["A1"] = df["A1"] = df["A1"].astype(str).str.split().str[0]

    return df

def update_tri1(db_path, row_id, table_name="T_Contrats"):

    if os.name == "posix":
        logging.exception("updating database not supported on linux")

    elif os.name == "nt":

        import pyodbc

        conn = pyodbc.connect(
            r"DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};"
            rf"DBQ={db_path};"
        )

        try:
            cursor = conn.cursor()

            cursor.execute(
                f"UPDATE [{table_name}] SET TRI1 = ? WHERE Id = ?",
                ("OK", row_id)
            )

            if cursor.rowcount == 0:
                raise ValueError(f"No row found with Id={row_id}")

            conn.commit()

        except Exception as e:
            conn.rollback()
            logging.debug(e)
            logging.exception("Could not execute query to access database")
            raise

        finally:
            conn.close()



def xlsx2pd(db_path, column_names):
    tab = pd.read_excel(db_path)
    # tab[column_names["colonne_date_in"]] = pd.to_datetime(self.tab[self.column_names["colonne_date_in"]]).dt.strftime("%d/%m/%Y")
    tab[column_names["colonne_date_in"]] = pd.to_datetime(tab[column_names["colonne_date_in"]], errors = "coerce")
    tab = tab.sort_values(column_names["colonne_date_in"], ascending=False)
    tab[column_names["colonne_date_in"]] = tab[column_names["colonne_date_in"]].dt.strftime("%d/%m/%Y")

    tab[column_names["colonne_date_out"]] = pd.to_datetime(tab[column_names["colonne_date_out"]], errors = "coerce")
    tab = tab.sort_values(column_names["colonne_date_out"], ascending=False)
    tab[column_names["colonne_date_out"]] = tab[column_names["colonne_date_out"]].dt.strftime("%d/%m/%Y")
    
    tab[column_names["colonne_registre_national"]] = tab[column_names["colonne_registre_national"]].astype(str)

    return tab



class DbData:

    def __init__(self, db_path : str, column_names : dict, import_method):
        self.column_names = column_names
        self.tab = import_method(db_path, column_names)

    def return_from_barcode(self, barcode : str) -> dict:
        res = self.tab.loc[self.tab[self.column_names["colonne_barcode"]] == barcode]
        
        if len(res) != 1:
            raise ValueError(
                f"Expected exactly one occurence for the contract {barcode}, found {len(res)}:\n{res}"
            )
            
        return res.iloc[0].to_dict()
            
    def return_from_RN(self, RN : int) -> dict:
        res = self.tab.loc[self.tab[self.column_names["colonne_registre_national"]] == str(RN)]
        
        if len(res) == 0:
            raise ValueError(
                f"Did not find a match in the database for {RN}"
            )
        # elif len(res) != 1:
        #     nunique_cols = [
        #         self.column_names["colonne_registre_national"],
        #         self.column_names["colonne_mail"], 
        #         self.column_names["colonne_nom"], 
        #         self.column_names["colonne_prenom"]
        #         ]
        #     if (len(res[nunique_cols].drop_duplicates()) != 1):
        #         logging.warning(
        #             f"Duplicates not matching in the table, taking more recent entry"
        #         )
            
        return res.iloc[0].to_dict()

    def return_from_a1(self, a1_number : str) -> dict:

        # res = self.tab.loc[self.tab["A1"] == a1_number]
        res = self.tab.loc[self.tab["A1"].astype(str).str.startswith(str(a1_number))]

        if len(res) == 0:
            raise ValueError(
                f"Did not find a match in the database for {a1_number}"
            )
        elif len(res) != 1:
            logging.warning(f"Expected one occurence for A1 {a1_number}, found {len(res)} (using most recent):\n{res}.")
            
        return res.iloc[0].to_dict()


class NRExtractor:

    def __init__(self, pdf_path:str):
        self.pdf_path = pdf_path

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        pass

    def extract(self, get_hash=False) -> dict:
        res = {
            "RN":None,
            "name": None,
            "date_in":None,
            "date_out":None,
            }

        with open(self.pdf_path, "rb") as fp:
            reader = pypdf.PdfReader(fp)
            text = reader.pages[0].extract_text()
            
            if get_hash:
                hasher = hashlib.sha256()
                for chunk in iter(lambda: fp.read(8192), b""):
                    hasher.update(chunk)
                res["hash"] = hasher.hexdigest()

        for line in text.split("\n"):

            if line.startswith("TRAVAILLEUR"):
                res["RN"] = line[13:34].replace(" ","")
                res["name"] = line[35:]
            elif line.startswith("WERKNEMER"):
                res["RN"] = line[11:32].replace(" ","")
                res["name"] = line[33:]

            elif line.startswith("Date de début de l'occupation"):
                date = line[31:48].replace(" ","")
                validate_date(date)
                res["date_in"] = date
            elif line.startswith("Begindatum tewerkstelling"):
                date = line[27:45].replace(" ","")
                validate_date(date)
                res["date_in"] = date

            elif line.startswith("Date de fin de l'occupation"):
                date = line[29:46].replace(" ","")
                validate_date(date)
                res["date_out"] = date
            elif line.startswith("Einddatum tewerkstelling"):
                date = line[26:44].replace(" ","")
                validate_date(date)
                res["date_out"] = date

            if not (None in res.values()):
                return res
            
        #try with pymupdf if did not work
        import fitz

        with fitz.open(self.pdf_path) as doc:
            doc = fitz.open(self.pdf_path)

        page = doc[0]
        blocks = page.get_text("blocks")
        for block in blocks:
            if block[5] == 101:
                res['RN'] = ''.join(block[4].split("\n")[:11])
                res['name'] = ' '.join(block[4].split("\n")[11:]).rstrip()
            elif block[5] == 106:
                blstr = ''.join(block[4].split("\n"))
                res['date_in'] = blstr[:2] + '/' + blstr[2:4] + '/' + blstr[4:8]
            elif block[5] == 107:
                blstr = ''.join(block[4].split("\n"))
                res['date_out'] = blstr[:2] + '/' + blstr[2:4] + '/' + blstr[4:8]
                break
        if not (None in res.values()):
            logging.warning(f"Alternative method for extraction. Check is ok for: \n{res}")
            return res

        raise ValueError(f"Could not extract info from {self.pdf_path}: {res}")

    def extract_NR_pypdf(self) -> int:
        reader = pypdf.PdfReader(self.pdf_path)
        text = reader.pages[0].extract_text()

        found = False
        
        for line in text.split("\n"):
            if line.startswith("TRAVAILLEUR"):
                found = True
                break

        if not found:
            raise Exception("No NISS found in pdf {self.pdf_path}")

        return int(line[13:34].replace(" ",""))


def info_from_RN(xlsx_data: DbData, file : str, get_hash : bool =False) -> dict:
    with NRExtractor(file) as ext:
        pdf_info = ext.extract(get_hash=get_hash)
    pdict = xlsx_data.return_from_RN(pdf_info["RN"])
    
    for item in [xlsx_data.column_names['colonne_mail'], xlsx_data.column_names['colonne_nom'], xlsx_data.column_names['colonne_prenom']]:
        if item not in pdict.keys():
            raise ValueError(f"Parameter '{item}' not found in the database")

    return pdict | pdf_info

def info_from_barcode(xlsx_data: DbData, file : str) -> dict:
    barcode = os.path.splitext(os.path.basename(file))[0]
    pdict = xlsx_data.return_from_barcode(barcode)
    
    for item in [xlsx_data.column_names['colonne_mail'], xlsx_data.column_names['colonne_prenom'], xlsx_data.column_names['colonne_date_in']]:
        if item not in pdict.keys():
            raise ValueError(f"Parameter '{item}' not found in the database")

    return pdict

def a1_selector(xlsx_data: DbData, file : str) -> dict:
    a1_number = os.path.basename(file).split('_')[0]
    pdict = xlsx_data.return_from_a1(a1_number)
    
    for item in [xlsx_data.column_names['colonne_mail'], xlsx_data.column_names['colonne_nom'], xlsx_data.column_names['colonne_prenom']]:
        if item not in pdict.keys():
            raise ValueError(f"Parameter '{item}' not found in the database")

    return pdict