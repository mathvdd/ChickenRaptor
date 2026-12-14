import os
import logging
import pandas as pd
from email.message import EmailMessage
import smtplib
from datetime import datetime
from rpt_config import validate_date, validate_path, validate_file_path
import shutil
import rpt_db_connect


def replace_in_text(to_parse : str, replace : dict, log_name : str):
    # check if parse words are known or throw an error
    for key, value in replace.items():
        if "{" + key + "}" in to_parse:
            to_parse = to_parse.replace("{" + key + "}", value)
    if (to_parse.count("{") + to_parse.count("}")) > 0: 
        raise Exception(f"Error reading {{}} parameters in parameter {log_name}")
    return to_parse


def make_and_send_email(pdict:dict, config:dict, attached:str | None = None):
    msg = EmailMessage()
    msg["to"] = pdict[config['colonne_mail'].get_value()]
    msg["from"] = config["sender_email"].get_value()

    ccs = []
    if config.get("cc_extra") is not None:
        ccs.append(config["cc_extra"].get_value())
    if config.get("cc_to_mailcont") is not None and config["cc_to_mailcont"].get_value():
        ccs.append(pdict['MAILCONT'])
    if len(ccs) > 0:
        msg["Cc"] = ", ".join(ccs)

    msg["subject"] = replace_in_text(
            to_parse = config["mail_subject"].get_value(),
            replace = {
                "date_in_xlsx" : pdict[config['colonne_date_in'].get_value()] if (config.get('colonne_date_in') ) else None,
                "date_out_xlsx" : pdict[config['colonne_date_out'].get_value()] if (config.get('colonne_date_out')) else None,
                "barcode" : pdict[config['colonne_barcode'].get_value()],
                "date_in" : pdict["date_in"] if pdict.get("date_in") else None,
                "date_out" : pdict["date_out"] if pdict.get("date_out") else None,
                "a1" : pdict["A1"] if pdict.get("A1") else None

            },
            log_name = "mail_subject")
            
    msg.set_content(
        replace_in_text(
            to_parse = config["mail_body"].get_value(),
            replace = {
                "prenom" : pdict[config['colonne_prenom'].get_value()].lower().capitalize(),
                "date_in_xlsx" : pdict[config['colonne_date_in'].get_value()] if (config.get('colonne_date_in') ) else None,
                "date_out_xlsx" : pdict[config['colonne_date_out'].get_value()] if (config.get('colonne_date_out') ) else None,
                "barcode" : pdict[config['colonne_barcode'].get_value()],
                "date_in" : pdict["date_in"] if pdict.get("date_in") else None,
                "date_out" : pdict["date_out"] if pdict.get("date_out") else None,
                "a1" : pdict["A1"] if pdict.get("A1") else None
            },
            log_name = "mail_body")
        .replace("\\n", "\n")
    )

    if attached is not None:
        with open(attached, "rb") as pdf_file:
            pdf_data = pdf_file.read()
            msg.add_attachment(
                pdf_data,
                maintype="application",
                subtype="pdf",
                filename=os.path.basename(attached)
            )

    with smtplib.SMTP_SSL(config["smtp_server"].get_value(), config["smtp_port"].get_value()) as server:
        # server.set_debuglevel(1)
        if config["enable_starttls"].get_value():
            server.starttls()
        server.login(config['sender_email'].get_value(), config['sender_pwd'].get_value())
        server.send_message(msg)

def send_emails_files(config: dict, perso_info_extract):

    
    db_data = rpt_db_connect.get_db(config)
    
    validate_path(config["to_send_folder_path"].get_value(), "to_send_folder_path")
    copy_after_send_path = validate_path(config["copy_after_send_path"].get_value(), "copy_after_send_path", none_allowed=True)
    
    if copy_after_send_path is None:
        logging.info("copy_after_send_path not defined, will not copy")
    
    files = []


    for f in os.listdir(config["to_send_folder_path"].get_value()):
        if (f.endswith('.pdf') or f.endswith('.PDF')):
            files.append(os.path.join(config["to_send_folder_path"].get_value(), f))
    logging.info(f"{len(files)} pdf files found")
    
    count = 0
    for f in files:
        
        count += 1
        pdict = perso_info_extract(db_data, f)

        ## check this log_name thing and pdf_info not always generated

        logging.info(f"{count}/{len(files)} Sending to {pdict[config['colonne_prenom'].get_value()]} {pdict[config['colonne_nom'].get_value()]} ({pdict[config['colonne_mail'].get_value()]})")

        make_and_send_email(pdict, config, f)
        
            

        if config.get("update_TRI1") is not None and config["update_TRI1"].get_value():

            db_path = validate_file_path(config["accdb_path"].get_value(), "accdb_path")
            rpt_db_connect.update_tri1(db_path, pdict["Id"])

        if copy_after_send_path is not None:
            logging.info(f"Copying {f}")
            shutil.copy(f, os.path.join(copy_after_send_path , os.path.basename(f)))

        if config["delete_after_sent"].get_value():
            # os.remove(f)
            logging.info(f"Deleting {f}")
            os.remove(f)



    if config.get("open_explorer") and config["open_explorer"].get_value():
        logging.info(f"Opening {config['copy_after_send_path'].get_value()} in the file explorer")
        if os.name == "posix":
            os.system(f"xdg-open {config['copy_after_send_path'].get_value()}")
        elif os.name == "nt":
            import subprocess
            subprocess.Popen(["explorer", config["copy_after_send_path"].get_value()])


def send_emails(config: dict):


    #more in rpt_db_connect
    logging.info(f"Reading {config['xlsx_manquants_path'].get_value()}")
    db_path = validate_file_path(config["xlsx_manquants_path"].get_value(), "xlsx_manquants_path")
    
    
    tab = pd.read_excel(db_path)

    tab[config["colonne_date_in"].get_value()] = pd.to_datetime(tab[config["colonne_date_in"].get_value()], errors = "coerce")
    tab[config["colonne_date_in"].get_value()] = tab[config["colonne_date_in"].get_value()].dt.strftime("%d/%m/%Y")

    tab[config["colonne_date_out"].get_value()] = pd.to_datetime(tab[config["colonne_date_out"].get_value()], errors = "coerce")
    tab[config["colonne_date_out"].get_value()] = tab[config["colonne_date_out"].get_value()].dt.strftime("%d/%m/%Y")

    count = 0
    for _, row in tab.iterrows():

        count += 1

        pdict = row.to_dict()

        logging.info(f"{count}/{len(tab)} Sending to {pdict[config['colonne_prenom'].get_value()]} {pdict[config['colonne_nom'].get_value()]} ({pdict[config['colonne_mail'].get_value()]})")    
                
        make_and_send_email(pdict, config)
        
        

