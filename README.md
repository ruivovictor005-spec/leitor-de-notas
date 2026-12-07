# Leitor de notas e documentos → Excel

Lê tudo o que o cliente mandou (PDF, foto, print, `.zip`, com subpastas) e gera uma planilha só,
com uma aba para cada tipo de documento. Funciona **offline e sem IA**.

## Como instalar (Windows 10/11)

Funciona também com o **Controle Inteligente de Aplicativos** do Windows 11 ligado. Não precisa desligar nenhuma
proteção nem ser administrador. A internet só é usada na instalação.

**1. Instale o Python.** Na Microsoft Store, procure por **Python Install Manager** (da Python Software Foundation)
e clique em Instalar. Ele também está em [python.org/downloads](https://www.python.org/downloads/).

**2. Abra o Terminal** (menu Iniciar, digite `Terminal` ou `PowerShell`) e rode estes três comandos, um de cada vez:

```powershell
py install 3.14
```

```powershell
py -V:3.14 -m pip install https://github.com/ruivovictor005-spec/leitor-de-notas/archive/refs/tags/v1.1.0.zip
```

```powershell
py -V:3.14 -m leitor_notas --criar-atalho
```

O primeiro instala a versão certa do Python, o segundo instala o programa e o terceiro cria o atalho
**Leitor de Notas** na Área de Trabalho. Se o primeiro disser que o Python 3.14 já está instalado, siga adiante.

Para desinstalar, apague o atalho e rode `py -V:3.14 -m pip uninstall leitor-de-notas`.

## Como usar

1. Extraia o `.zip` do cliente numa pasta.
2. Dê **duplo clique** no atalho **Leitor de Notas** e escolha a pasta, ou **arraste a pasta** para cima do atalho.
3. No fim aparece a contagem (conferidos / para revisar) e a pergunta se quer abrir a planilha.
   Ela se chama `LEITURA - <nome da pasta>.xlsx` e fica **dentro da própria pasta**.

Também dá para arrastar o `.zip` direto. A leitura é a mesma, mas os links da planilha para abrir cada
arquivo só funcionam quando a pasta está extraída.

Observações:

- Se a planilha estiver aberta no Excel, ele salva com a data e a hora no nome em vez de dar erro.
- Modo texto (script / agendador): `py -V:3.14 -m leitor_notas "C:\pasta" --terminal [--saida arquivo.xlsx] [--sem-ocr]`.

### E o `LeitorDeNotas.exe`?

O `.exe` da [versão 1.0.0](https://github.com/ruivovictor005-spec/leitor-de-notas/releases/tag/v1.0.0) dispensa o
Python, mas **não tem assinatura digital**. Com o Controle Inteligente de Aplicativos ligado, o Windows 11 o bloqueia e
não oferece opção de liberar. Nesse caso, use a instalação acima em vez de desligar a proteção.

Em computador de empresa, o antivírus ou uma regra interna pode bloquear qualquer uma das duas formas. Aí, peça ao TI.

## As abas da planilha

| Aba | O que tem |
|---|---|
| Resumo geral | todos os documentos, um por linha, com situação do pagamento e os documentos ligados a ele |
| Notas fiscais | NF-e, NFS-e, NFC-e e NFCom: número, emitente, datas, parcelas, bruto, retenções uma a uma, líquido |
| Boletos | boletos, contas de consumo e fatura do cartão, com linha digitável, vencimento e a nota que cobram |
| Comprovantes | PIX, boleto pago, transferência e tributo, com o documento que cada um pagou |
| Baixas | uma linha por parcela: nota, fornecedor, vencimento, data e valor pago, juros, desconto |
| Cartão | cada lançamento da fatura, com a nota ou invoice correspondente, ou SEM DOCUMENTO |
| Invoices | faturas e recibos de fornecedores do exterior e de assinaturas |
| Guias de tributos | DARF, DAS, DARE e FGTS, com uma linha por código de receita |
| Outros documentos | recibos, RPA, folha, notas de débito, pedidos |
| Conferir | tudo o que pede um olhar humano, com o motivo |
| Arquivos | o que foi feito com cada arquivo da pasta, inclusive cópias e os que não são lidos |

Uma aba só aparece se houver documento daquele tipo. No Resumo geral, a mesma compra pode ocupar mais de uma
linha (nota, boleto e comprovante): filtre a Categoria antes de somar.

### Aba Baixas

- **Sim**: nota conferida e pagamento identificado.
- **Conferir**: há pagamento, mas algo precisa ser visto antes (a coluna "O que conferir" diz o quê).
- **Não**: não há comprovante nem lançamento de cartão na pasta.

É a base para a baixa em lote no Domínio. O arquivo de importação em si **ainda não é gerado**: falta o
leiaute oficial (Utilitários > Importação > Importação Padrão > Leiaute Domínio Sistemas com Separador).

## Como ele garante a leitura

Um documento só sai como **OK** se passar em todas as conferências do seu tipo. Senão sai como **REVISAR**, com o motivo.

- **NFS-e**: bruto − descontos − retenções = líquido; soma das retenções = total impresso; CNPJ com dígito válido;
  no padrão nacional, CNPJ, número e mês batendo com a chave de acesso.
- **NF-e**: chave de 44 dígitos com dígito verificador, e CNPJ, série, número e mês batendo com ela; total da nota
  fechando com produtos, desconto, ST, frete, seguro, outras despesas e IPI; soma das parcelas = valor da fatura.
- **Boletos, contas e guias**: dígitos verificadores da linha digitável; valor e vencimento iguais aos do código de barras.
- **Cartão**: a soma dos lançamentos lidos tem de ser igual ao total impresso na fatura.
- **Escaneados, fotos e prints**: lidos pelo reconhecedor de texto que já vem no Windows 10/11 (OCR, sem internet).
  OCR pode trocar um dígito, por isso **sempre saem como REVISAR**. Se o OCR não estiver disponível no computador,
  o programa avisa e esses documentos ficam na aba Conferir.

Um pagamento só é ligado a uma nota quando há uma prova forte (linha digitável) ou pelo menos duas informações
batendo, como CNPJ + valor ou valor + data + nome. A coluna "Como foi identificado" mostra o critério usado.

Limites conhecidos:

- "OK" quer dizer que as conferências fecharam, não que um humano olhou. Em campos sem conferência possível
  (nome, descrição) pode haver imperfeição.
- Comprovantes: os formatos do **Itaú** são lidos campo a campo. Os de outros bancos têm leitura genérica e saem como REVISAR.
- Fatura de cartão: só o modelo do Itaú empresarial.
- NFS-e municipal: São Paulo, Barueri e Osasco (NF-R). As demais no padrão nacional. Outros modelos saem como REVISAR.
- NF-e: o DANFE não tem campo de retenções federais; se houver, só aparece nas informações complementares e não é lida.
- Arquivos Excel, Word e TXT da pasta são listados na aba Arquivos, mas não são lidos.

## Pelo Python e para gerar o `.exe` de novo

```powershell
pip install -r requirements.txt pyinstaller
```

```powershell
python ler_notas.py "C:\caminho\da\pasta"
```

```powershell
python -m PyInstaller --noconfirm --onefile --windowed --name LeitorDeNotas ler_notas.py
```

O resultado sai em `dist\LeitorDeNotas.exe`. Com `--onedir` no lugar de `--onefile` sai uma pasta, que abre mais
rápido e costuma ser menos barrada por antivírus. Se o `pip install pyinstaller` falhar por caminho longo, crie o
ambiente virtual num caminho curto (ex.: `C:\b\venv`).

## Onde mexer no código

- `leitor_notas/layouts/`: um arquivo por modelo, com `reconhece(pagina)` e `ler(pagina, arquivo)`.
  Para um modelo novo, crie o arquivo e inclua-o em `LAYOUTS`, em `leitor_notas/leitor.py`.
- `leitor_notas/validacao.py`: conferências das notas.
- `leitor_notas/cruzamento.py`: liga nota, boleto, comprovante e cartão.
- `leitor_notas/planilha.py`: as abas e as colunas.
- `leitor_notas/ocr.py`: leitura de escaneados.

## Testes

Os testes comparam, campo a campo, o que foi lido do PDF com o XML da nota.

```powershell
python testes\testar_gabarito.py testes\amostras
```

```powershell
python testes\testar_gabarito_nfe.py testes\nfe_amostras testes\nfe_wizard
```

| Conjunto | Resultado |
|---|---|
| NFS-e nacional (240 notas fictícias, PDF do gerador oficial da Receita) | 0 campos divergentes |
| NF-e (114 DANFEs de dois geradores diferentes) | 1 campo divergente (o próprio PDF imprime a chave cortada); 9 saem como REVISAR |

`testes/gerar_notas_teste.py` e `testes/gerar_nfe_teste.py` criam mais notas fictícias. As 114 NF-e incluem 34
DANFEs feitos com NF-e públicas de empresas reais (projeto nfelib), que não ficam neste repositório. Documentos de
clientes também não: o `.gitignore` deixa de fora as planilhas geradas.
