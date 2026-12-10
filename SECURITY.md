# Sicurezza

## Versioni supportate

Remige è in fase alpha: le correzioni di sicurezza arrivano solo sull'ultima versione pubblicata.

| Versione | Supportata |
|---|---|
| ultima pubblicata su PyPI | ✅ |
| precedenti | ❌ |

## Segnalare una vulnerabilità

**Non aprire una issue pubblica**: chiunque potrebbe sfruttare il problema prima che sia corretto.

Usa invece la segnalazione privata di GitHub:
[**Security → Report a vulnerability**](https://github.com/Alessio-Siciliano/remige/security/advisories/new).
La segnalazione resta visibile solo a te e ai manutentori.

Indica, se puoi:

- la versione di Remige e di Python;
- il modulo coinvolto (es. `remige.modules.storage`);
- i passi o un piccolo script per riprodurre il problema;
- l'impatto che ti aspetti (lettura di file, esecuzione di codice, ...).

Riceverai una prima risposta entro 7 giorni. Una volta pubblicata la correzione, la
vulnerabilità viene resa pubblica in un advisory su GitHub, con il tuo nome se lo desideri.

## Cosa rientra

Sono particolarmente importanti le protezioni dei moduli inclusi:

- `remige.modules.storage`: percorsi che escono dalla cartella dello storage
  (`../`, percorsi assoluti, link simbolici);
- `remige.modules.archive`: *zip slip* e *zip bomb* in `ZipArchiver.extract()`;
- `remige.modules.mail`: la cifratura della connessione SMTP (STARTTLS, attivo di default),
  che protegge le credenziali;
- l'isolamento degli scope: dati di una richiesta visibili da un'altra richiesta.
