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

## Verificare un pacchetto

Dalla versione 0.1.0a7 wheel e sdist hanno un'**attestazione di provenienza** firmata con
Sigstore: dimostra che il file è stato costruito dal workflow di rilascio di questo repository,
partendo da un commit preciso, e non modificato dopo. Sono gli stessi file su PyPI e sulla
release di GitHub, quindi la verifica vale per entrambi:

```bash
pip download remige==0.1.0a7 --no-deps -d pacchetti/
gh attestation verify pacchetti/remige-0.1.0a7-py3-none-any.whl --repo Alessio-Siciliano/remige
```

Oppure con il file `remige-<versione>.sigstore.json` allegato alla release, invece
dell'attestazione salvata su GitHub:

```bash
gh attestation verify remige-0.1.0a7-py3-none-any.whl --repo Alessio-Siciliano/remige \
    --bundle remige-0.1.0a7.sigstore.json
```

Su PyPI le attestazioni sono anche nella pagina di ogni file ("Provenance").

## Cosa rientra

Sono particolarmente importanti le protezioni dei moduli inclusi:

- `remige.modules.storage`: percorsi che escono dalla cartella dello storage
  (`../`, percorsi assoluti, link simbolici);
- `remige.modules.archive`: *zip slip* e *zip bomb* in `ZipArchiver.extract()`;
- `remige.modules.mail`: la cifratura della connessione SMTP (STARTTLS, attivo di default),
  che protegge le credenziali;
- l'isolamento degli scope: dati di una richiesta visibili da un'altra richiesta.
