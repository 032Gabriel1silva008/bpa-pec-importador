# Importador CEAE — PEC e BPA

Aplicação local para Windows que importa atendimentos do CEAE, consulta o PEC e-SUS em modo somente leitura, revisa divergências e inclui somente registros novos no Firebird 1.5 do BPA Magnético. A remessa final continua sendo gerada pelo próprio BPA, depois da consistência.

## Tecnologia escolhida

Python 3.12 foi escolhido porque reúne, no mesmo runtime para Windows, Playwright com Microsoft Edge, leitura de Excel, PDF, OCR opcional, acesso ao Gerenciador de Credenciais e uma interface HTTP local. FastAPI atende somente em `127.0.0.1`, usando uma porta local disponível escolhida a cada execução; o acesso começa por um token secreto e passa para uma sessão protegida. Os binários `isql` e `gbak` do Firebird 1.5 já validados neste computador são usados como `fb_query.exe` e `fb_backup.exe`; isso evita depender de um driver moderno incompatível com a base legada.

## Instalação e abertura

1. Abra PowerShell uma única vez na pasta do projeto.
2. Copie `data/config.example.json` para `data/config.json` e ajuste os caminhos e a URL do seu ambiente.
3. Copie `data/profissionais.example.json` para `data/profissionais.json` e cadastre localmente os profissionais autorizados.
4. Coloque em `firebird/bin/` os clientes legados compatíveis descritos no arquivo dessa pasta.
5. Execute `powershell -ExecutionPolicy Bypass -File .\scripts\instalar.ps1`.
6. Use o atalho **Importador CEAE — PEC e BPA** na Área de Trabalho. Não é necessário abrir terminal nas execuções normais.
7. Na primeira utilização, informe a credencial Firebird e, opcionalmente, a credencial PEC. Elas são armazenadas pelo Windows Credential Manager, nunca em JSON ou log.

Também é possível usar `ABRIR_IMPORTADOR.cmd`. Para instalar OCR: `powershell -ExecutionPolicy Bypass -File .\scripts\instalar.ps1 -ComOCR`.

## Fluxo de uso

### Com planilha

1. Baixe o modelo Excel no painel ou escolha um `.xlsx`, `.csv` ou `.tsv` pelo seletor do Windows.
2. Informe explicitamente a competência `AAAAMM` e importe.
3. Revise linhas, profissionais, datas, CPFs, nascimentos e CIDs. A planilha serve para pesquisa; nome e dados finais vêm do PEC.
4. Clique em **Incluir todos para consultar no PEC**. Faça login manualmente se necessário. Para lotes de planilha, o robô consulta somente `/cidadao`; a ausência do atendimento na Lista de atendimentos não bloqueia a produção informada.
5. O Cadastro individual complementa os dados demográficos e confirma a identidade do paciente. Divergências de CPF ou nascimento e resultados cadastrais ambíguos nunca são confirmados automaticamente.
6. Resultado cadastral zero vira `IGNORADO_PEC`; múltiplos cadastros ou divergência de identidade viram `AGUARDANDO_CONFIRMACAO`; falha individual vira `ERRO_TECNICO` e os demais continuam.
7. Gere o PDF de divergências e o lote final. Itens aguardando confirmação nunca entram na prévia de gravação.
8. Gere a prévia Firebird. O sistema lê a base ativa, valida CIDs, vínculos, procedimentos, duplicidades, folhas e sequências. Atendimentos novos são separados dos registros existentes cujo CID está vazio.
9. Revise competência, profissional, data, folha e sequência. Digite exatamente `ADICIONAR`.
10. A aplicação verifica se `bpamag.exe` está fechado, reabre e revalida o banco, recalcula a prévia, cria e valida um `.fbk`, executa uma transação com um único `COMMIT` e verifica cada inclusão.
11. Abra o BPA Magnético, execute a consistência e exporte pelo próprio BPA. A aprovação final depende da consistência do BPA, da exportação e do processamento pelo gestor/SIA.

### Sem planilha

1. Na página inicial, abra **Buscar sem planilha**.
2. Informe a competência de apresentação e as datas inicial e final.
3. Clique em **Buscar atendimentos no PEC**. Se solicitado, entre e selecione seu acesso na janela do PEC.
4. Mantenha a janela automatizada aberta. O sistema aplica o período, considera atendimentos em andamento, em escuta inicial e realizados, e usa somente **Visualizar atendimentos do dia**.
5. Se a sessão cair ou a paginação falhar, o importador tenta reabrir a lista, reaplicar os filtros e retomar a leitura. Faça login novamente se o PEC pedir. A retomada usa o progresso guardado enquanto o importador estiver aberto.
6. Se a opção **Visualizar atendimentos do dia** estiver desativada, o importador indica o item como ignorado. A busca tenta ler novamente os resumos pendentes na mesma página. Quando o resumo é do paciente do cartão, mas diverge em data ou profissional, o cartão fica pendente na revisão do lote. A gravação no BPA exige um atendimento confirmado.
7. Ao final, o lote é criado com paciente, nascimento, data e profissional extraídos da Lista de atendimentos. O mesmo paciente com profissionais diferentes permanece em linhas distintas.
8. No lote criado, use **Trazer CIDs da planilha** para enviar a planilha preenchida. O CID só é associado quando CPF, data do atendimento e profissional correspondem ao mesmo registro. O mesmo paciente com outro médico ou em outro dia não recebe o CID por engano.
9. Clique em **Consultar todos no PEC** para complementar os dados pelo Cadastro individual. O cruzamento dos CIDs pode ser feito antes ou depois dessa consulta, mas sempre antes da prévia Firebird. Depois, siga a revisão, prévia e confirmação protegida já existentes.

## Regras implementadas

- CPF é sempre texto, recebe zeros à esquerda até 11 dígitos e é exibido formatado; CPF e CNS são mascarados em logs e relatórios gerais.
- Duplicidade real é somente a mesma identidade, profissional e data. O mesmo paciente pode aparecer com profissionais ou datas diferentes.
- Por padrão a duplicidade real é ignorada. Na revisão do lote, **Somar duplicados na quantidade** faz o paciente repetido entrar uma única vez no BPA com `PRD_QT_P` igual ao número de atendimentos (ex.: duas vezes com a mesma médica no dia 13 → uma linha com quantidade 2). As repetições ficam como `SOMADO_NA_QUANTIDADE`. Só soma linhas com CPF válido; **Voltar a ignorar duplicados** desfaz. A opção invalida a prévia anterior. Se o atendimento já existir no BPA, a quantidade gravada lá é preservada e a prévia mostra um aviso.
- Cada profissional tem sua sequência própria. Datas são ordenadas; até 20 pacientes ocupam a folha; a 21ª linha abre outra; datas e profissionais nunca são misturados.
- Folhas existentes não são renumeradas. Uma sequência livre da mesma data é preenchida; data nova usa a próxima folha depois da maior existente.
- Profissional é identificado pelo CNS. O nome aceita acentos, preposições e abreviações apenas na importação.
- Nos lotes originados da Lista de atendimentos do PEC, os CIDs de uma planilha são cruzados pela chave CPF + data + profissional. Linhas sem correspondência, inválidas ou com CIDs conflitantes ficam sem CID; uma prévia anterior é invalidada e deve ser gerada novamente.
- Médicos usam `0301010072`; demais profissionais usam `0301010048`. Um profissional marcado localmente com `create_if_missing` pode ter seu vínculo criado com `INSERT ... WHERE NOT EXISTS` na primeira gravação que precisar dele.
- CID é opcional, perde o ponto e é consultado em `S_CID`. CID múltiplo, ilegível ou ausente na tabela fica vazio com aviso.
- Se o atendimento já existir, o CID só é completado quando houver correspondência única de CPF + data + profissional, o CID atual estiver vazio e a planilha trouxer um CID válido. CIDs já preenchidos nunca são substituídos.
- CADCNS é localizado primeiro por CNS, depois CPF e nascimento, com escolha determinística pelo maior `ID_CADCNS`. Grafia diferente não bloqueia identidade confirmada. Cadastro antigo nunca é alterado.
- O CNS do paciente é opcional. Sem um CNS válido, a prévia usa o CPF válido e o campo de CNS fica em branco no BPA.
- Na revisão do lote, **Ignorar linhas sem endereço** marca de uma vez os atendimentos confirmados sem logradouro. A ação invalida uma prévia anterior; gere outra antes de gravar.
- Nome, mãe, logradouro, número, complemento, bairro e e-mail respeitam os limites observados do banco. O valor completo fica na revisão e o ajuste legado gera aviso.
- Tipo de logradouro usa `081`; Brasileira vira `010`; Carangola vira IBGE `311330`, sem aplicar esse IBGE a outra cidade.
- O SQL de lote é CP1252, termina com quebra de linha, usa `SET BAIL ON`, transação explícita e um único `COMMIT`. Assim, qualquer erro interrompe o script antes do commit. Inclusões usam `INSERT ... WHERE NOT EXISTS`. O executor só aceita `UPDATE` em `S_PRD`, com o atendimento identificado exatamente (profissional, CNES, CBO, competência, data, folha, sequência e CPF), e somente nestes campos: `PRD_CID`, apenas quando o campo está nulo/vazio, sem nunca sobrescrever um CID existente; `PRD_UID`, `PRD_FLH` e `PRD_SEQ`, sempre juntos, para corrigir o CNES com nova folha e sequência; e `PRD_DTATEN`, para corrigir datas com dia e mês invertidos que caem na competência. Qualquer outro `UPDATE`, todo `DELETE` e alterações de esquema são recusados pelo executor.
- Retry lê novamente o banco, classifica itens já existentes e tenta somente os pendentes.

## Arquivos do lote

Cada lote fica em `outputs/<id-do-lote>/` e pode conter `revisao_planilha.json`, `revisao_final.json`, `lote_revisado.json`, `previa_firebird.json`, `relatorio_divergencias.pdf`, `relatorio_ignorados.csv`, `auditoria_importacao.json` e `resultado_gravacao.json`. SHA-256 protege a planilha e cada revisão; alteração invalida a prévia.

Os backups ficam em `backups/BPAMAG_ANTES_IMPORTACAO_AAAAMMDD_HHMMSS.fbk`. A aplicação nunca restaura backup automaticamente.

Retenção: depois de uma gravação **totalmente verificada**, a aplicação mantém os 5 backups mais recentes e apaga os mais antigos. Se a gravação tiver qualquer falha de verificação, nenhum backup é apagado. Só são considerados arquivos com o nome exato acima; cópias manuais ou com outro nome na pasta nunca são apagadas. Para mudar a quantidade, inclua `"backups_manter": N` (1 a 50) em `data/config.json`. O painel inicial mostra quantos backups estão guardados e o espaço ocupado.

## Segurança e LGPD

- Servidor vinculado exclusivamente a `127.0.0.1`, em uma porta local disponível. Somente o próprio computador pode estabelecer conexão.
- O token de 256 bits é usado apenas no primeiro acesso. Depois da validação, ele é retirado da URL e substituído por uma sessão local de 8 horas em cookie `HttpOnly` e `SameSite=Strict`.
- Não há publicação em rede, túnel, domínio externo ou acesso por outros computadores nesta versão.
- CSP, `Cache-Control: no-store`, `X-Frame-Options: DENY` e `Referrer-Policy: no-referrer` continuam ativos.
- Senhas ficam no Credential Manager nos alvos `BPA_PEC_IMPORTADOR_FIREBIRD` e `BPA_PEC_IMPORTADOR_PEC` e chegam ao Firebird somente por ambiente do subprocesso.
- Nenhuma senha é passada na linha de comando, arquivo SQL, JSON ou log.
- O perfil persistente do Edge fica em `.pec_profile`; restrinja o acesso ao usuário do Windows e encerre a sessão ao trocar de operador.
- Os testes usam somente identidades sintéticas. Não copie artefatos de lote para serviços de nuvem ou canais não autorizados.

## Testes

Execute `powershell -ExecutionPolicy Bypass -File .\scripts\testar.ps1`.

O teste Firebird controlado é opt-in e exige o BPA fechado:

```powershell
$env:RUN_FIREBIRD_ROLLBACK='ADICIONAR'
.\scripts\testar.ps1
Remove-Item Env:RUN_FIREBIRD_ROLLBACK
```

Ele insere um profissional sintético dentro de uma transação, confirma sua existência ali, executa `ROLLBACK` e confirma ausência posterior. Nunca deixa paciente ou produção no banco.

## Estrutura

```text
bpa_pec_importador_v2/
  app/
    main.py, config.py, models.py, security.py, credentials.py, logging_safe.py
    services/        # planilha, PEC, OCR, pacientes, profissionais, CID, folhas, lote, relatório
    repositories/    # revisão, auditoria e consultas Firebird
    firebird/         # runner 1.5, metadados, SQL, backup e verificação
    web/              # rotas, templates e CSS
  data/               # exemplos públicos; configuração e profissionais reais ficam somente no computador
  firebird/bin/       # instruções para dependências legadas instaladas localmente
  outputs/            # artefatos locais por lote
  backups/            # backups .fbk
  tests/              # unitários, regressão, interface e integração rollback
  scripts/            # instalar, executar, testar e criar atalho
  requirements.txt, requirements-ocr.txt, pyproject.toml
  ABRIR_IMPORTADOR.cmd
```

## Inspeção deste ambiente e fontes oficiais

A inspeção somente leitura confirmou `CADCNS`, `CADMED`, `CADMED_CBO_CNES`, `S_PRD` e `S_CID`, 91 colunas relevantes, `CADMED_NOME` com 30 caracteres, as 52 colunas de `S_PRD` e os limites descritos no projeto. `S_PACBO.PACBO_PA` guarda nove dígitos; o dígito verificador é mantido no código completo gravado em `S_PRD.PRD_PA`.

As regras variam por competência. Por isso o aplicativo valida contra as tabelas efetivamente carregadas no BPA e deixa a consistência final para o BPA/SIA. Referências oficiais consultadas em 17/07/2026:

- Portal oficial do [BPA/SIA — arquivos, manual e layout](https://sia.datasus.gov.br/documentos/listar_ftp_bpa.php).
- [BPA na Wiki oficial do Ministério da Saúde](https://wiki.saude.gov.br/sia/index.php/BPA), inclusive o alerta de LGPD.
- [Downloads oficiais do SIGTAP](https://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp).
- [Atributos e vigência de procedimentos no SIGTAP](https://wiki.datasus.gov.br/sigtap/index.php/Gerais).

## Limitações reais

- O PEC é um sistema externo municipal. Seletores foram implementados a partir da interface atualmente observada, mas uma mudança de tela pode produzir `ERRO_TECNICO`; o sistema não tenta contornar ou alterar o PEC.
- O OCR é opcional e conservador: renderiza páginas e gera candidatos por célula para revisão humana. Nenhuma linha de OCR é incluída automaticamente.
- A aplicação não promete aprovação no SIA/SUS e não gera diretamente `.JUL`, `.AGO` ou outra remessa definitiva.
- Não foi feita gravação definitiva de produção durante a entrega. Apenas o teste sintético com `ROLLBACK` foi executado; a primeira inclusão definitiva exige a confirmação textual na interface.
