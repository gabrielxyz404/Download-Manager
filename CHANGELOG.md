# Novidades do Flow Downloads

## 0.9.38

- Painel da direita: com o Windows a 125% ou 150% (letras maiores), o terceiro botão ("Excluir") ficava cortado. O painel agora cresce com a escala do ecrã.

## 0.9.37

- As versões novas só são publicadas quando o autor decide (antes, cada alteração testada era publicada logo para todos).
- README para quem chega pela primeira vez: link direto para o instalador, uma imagem da app, como passar o aviso do Windows (SmartScreen) e onde está a pasta da extensão.
- Painel de detalhes: "1 ativa" em vez de "1 ativas".
- O projeto mudou para **github.com/zivolabs/Flow-Downloads**: as atualizações, o formulário de problemas e a licença usam o endereço novo. O titular dos direitos passa a ser Zivo Labs.
- Página do projeto também em inglês (`README.en.md`).

## 0.9.36

- **Licença**: o Flow Downloads passa a ter uma licença própria (`LICENSE.txt`). É **freeware**: grátis para usar, em casa ou no trabalho, e pode partilhar-se o instalador oficial; o código está à vista, mas copiá-lo, distribuir versões alteradas ou vender a app precisa de autorização do autor.
- O instalador mostra a licença antes de instalar, e a app mostra-a em **⚙ → Ajuda → Licença**. O "Sobre" diz o autor.
- **Reportar um problema** (⚙ → Ajuda): abre o formulário do projeto no GitHub com a versão e o sistema já preenchidos. Formulários próprios para problemas e sugestões.
- README: secção "Licença e apoio", com os componentes de outros (Python, yt-dlp, libtorrent, FFmpeg) e as suas licenças.

## 0.9.35

**Novidades**
- **Procurar na lista** (**Ctrl+F**, ou ⚙ → Downloads): filtra por nome ou site e diz quantos encontrou. Enter vai para a lista, Esc fecha.
- **Renomear** um download (**F2**, ou botão direito → Renomear): um concluído é renomeado no disco; um que ainda não terminou fica com o nome novo quando terminar.
- **Atalhos na lista**: **Espaço** pausa ou retoma os escolhidos, **Enter** abre o ficheiro, **Ctrl+Shift+Delete** remove os concluídos.
- **Retoma sozinho quando a internet volta**: um download que falhou por falta de ligação (depois de esperar por ela) recomeça logo que o servidor volte a responder. Na lista aparece "Sem ligação: retoma sozinho quando a internet voltar". Pode desligar-se em Configurações → Downloads.
- **Progresso no botão da barra de tarefas do Windows**, como o Explorador ao copiar. Fica vermelho se um download falhar, até voltares à janela.
- **Gráfico de velocidade** no painel da direita: os últimos 2 minutos do download escolhido.
- **Exportar e importar links** (⚙ → Downloads): guarda os links da lista (ou só dos escolhidos) num `.txt`, e volta a carregá-los.
- **Arrastar para a janela** (Windows): links do navegador, ficheiros `.torrent`, atalhos `.url` e listas `.txt`.

**Correções**
- Carregar em Pausar e logo a seguir em Retomar deixava o download pausado (o Retomar era ignorado enquanto ele ainda estava a parar).
- README atualizado: FTP e torrents já funcionam, escolher vários, a chave da extensão (0.9.15).
- Testes de torrent e o teste longo do Windows mais estáveis; limpeza de código não usado.

## 0.9.34

**Escolher vários downloads arrastando o rato, como no Explorador do Windows**
- Carrega no **botão direito**, arrasta por cima das linhas e solta: ficam todas escolhidas e abre o menu para elas (Excluir N downloads, Pausar, Mover para fila...).
- Com o **botão esquerdo**, arrasta a partir do espaço vazio por baixo da lista.
- Com **Ctrl**, junta à escolha que já tinhas. Ao chegar ao fundo ou ao topo da lista, ela anda sozinha.
- Arrastar uma linha com o botão esquerdo continua a mudar a ordem da fila. Um clique simples com o botão direito abre o menu como antes.

## 0.9.33

**Correções de segurança** (depois de uma auditoria de segurança à app e à extensão)

⚠️ **Atualiza também a extensão** (versão 0.9.15): em brave://extensions, carrega em ↻ na extensão Flow Downloads (ou instala a nova). A app passou a exigir uma chave secreta que só a extensão nova sabe pedir; a antiga deixa de conseguir mandar downloads para a app.

- **Ligação com o navegador protegida por uma chave**: cada utilizador do computador tem a sua chave, num ficheiro que só ele pode ler. Sem ela, nenhum outro programa consegue mandar a app baixar, pausar ou apagar coisas. E a extensão só envia os teus cookies de login depois de a app provar que tem a chave (antes, qualquer programa que ocupasse a porta da app os recebia).
- A extensão só aceita ordens do seu próprio menu; as páginas da internet só podem pedir "este link fica no navegador".
- **Comando no fim do download**: um nome de ficheiro ou um link com símbolos como `&`, `%`, `|` ou `$( )` já não consegue correr comandos (no Windows e no Linux).
- **Logins e cookies** já não seguem um redirecionamento para outra porta, nem de https para http (onde qualquer pessoa na mesma rede os podia ler).
- Nomes de ficheiro com caracteres invisíveis que trocam a ordem do texto (um `.exe` disfarçado de `.jpg`) ficam limpos.
- Um ficheiro comprimido feito para crescer sem fim ao abrir é parado antes de encher o disco.
- Listas de links em série enormes (`[0-99999999999]`), vídeos DASH com milhões de partes e partes de vídeo grandes já não enchem a memória.
- A lista de downloads (que guarda cookies) fica só legível por ti desde o primeiro byte.
- Torrents: "excluir com os ficheiros" nunca apaga nada fora da pasta do torrent.
- A pergunta "Download repetido" vinda do navegador não rouba o teclado, e Enter baixa de novo em vez de abrir o ficheiro antigo.
- O caminho que a extensão diz onde guardou o ficheiro tem de ser do mesmo tipo do download.

## 0.9.32

**Melhorias de design** (depois de uma análise de usabilidade e acessibilidade)
- Na lista, um download parado diz porquê na coluna Velocidade: **॥ Pausado**, **⚠ Erro** ou **Na fila**. Antes parecia igual aos que estão a baixar, a não ser que ligasses a coluna Estado.
- A linha escolhida vê-se muito melhor, nos dois temas (útil para escolher vários de uma vez).
- As caixas de escolha mostram um **✓** em vez de um ✗ (que parecia dizer "não").
- Os campos de texto têm uma borda visível.
- No mapa das partes, os bocados "a meio" distinguem-se melhor dos que faltam.
- Os botões só com ícone (**+**, **◐**, **⚙**) dizem o que fazem quando passas o rato por cima. No painel da direita, **✕** passou a **Excluir**.
- Na janela Adicionar URL, **Baixar agora** é o botão principal (Enter faz o mesmo).
- Com o teclado (Tab), vê-se em que botão estás.
- As mesmas palavras em toda a app: **ficheiro** (não "arquivo"), **ligações** (não "conexões"), **Estado** (não "Status").
- O texto de ajuda com vários downloads escolhidos já não fica cortado.

## 0.9.31

**Apagar vários downloads de uma vez**
- Escolhe vários na lista com Ctrl+clique ou Shift+clique, ou todos com **Ctrl+A**, e carrega em Delete. Dica: clica em **Concluídos** na barra do lado, depois Ctrl+A e Delete.
- Com vários escolhidos, o painel do lado diz quantos são (concluídos, a baixar, pausados, tamanho total) e tem um botão **Excluir N**. Também tem Pausar e Retomar para todos.
- Se só escolheste downloads concluídos, a pergunta é só uma: tirar da lista (os arquivos continuam no disco).
- **Remover concluídos da lista** agora também está no menu do botão direito, e pede confirmação a dizer quantos são.

**Novo menu ⚙ e novo menu do botão direito**
- Desenhados pela própria app com as cores do tema claro ou escuro: sem as bordas grossas do Windows, com linhas mais espaçadas, uma faixa por baixo do rato, os atalhos em cinzento e › nos submenus.
- O menu ⚙ ficou mais curto: **Velocidade** junta o modo de velocidade, o limitador e os limites por site, e **Ajuda** junta atualizações, extensão, relatório e Sobre.
- Funciona com o teclado: setas, Enter e Esc.
- Corrigido: no modo de velocidade, “Máxima” não aparecia escolhida quando nunca tinhas mudado o modo.

## 0.9.30

**Novo: torrents** (links magnet e ficheiros `.torrent`).
- Cola um link magnet ou um link `.torrent` na barra, usa ⚙ → **Abrir ficheiro .torrent** (Ctrl+O), ou clica com o botão direito num link magnet no navegador → Baixar com Flow Downloads.
- Antes de começar, a app mostra os ficheiros do torrent: escolhe só os que queres (clica para tirar ou pôr) e a pasta.
- Num link magnet, a app pede primeiro a lista de ficheiros aos outros computadores; nada é baixado até escolheres.
- Pausar e continuar funciona, mesmo depois de fechar a app: continua de onde parou.
- Respeita o modo de velocidade (Máxima, Normal, Baixa), o limite de cada download e o proxy das Configurações.
- Nos detalhes: quantos parceiros, o que está a receber e o que está a enviar.
- Quando acaba, deixa de partilhar (os ficheiros ficam onde estão).
- No Windows, os links magnet e os ficheiros `.torrent` passam a abrir no Flow Downloads (pode desligar em Configurações → Atualizações → Torrents).
- O suporte a torrents é instalado uma vez, quando o pedes (≈ 5 MB, a mesma biblioteca do qBittorrent), e só fica nesta app. Por isso o instalador não ficou maior.

## 0.9.29

**Mais leve com a janela aberta**, sobretudo com listas grandes. Medido com 3000 downloads na lista:
- Atualizar a lista: **13,8 ms** em vez de 34,6 ms (2,5× menos). Os downloads parados ou concluídos já não são redesenhados duas vezes por segundo.
- Processador com a janela aberta e nada a baixar: **3× menos** (320 ms em vez de 1020 ms a cada 30 s). A limpeza de memória completa passou a ser feita uma vez por minuto; a cada 3 s só limpa o que é recente.
- Gravar a lista de downloads: **8 ms** em vez de 42 ms (5× mais rápido), sem os downloads terem de esperar por isso.

Também medido e já estava bem (não mexi): a app em segundo plano gasta 0 de processador e 21 MB de memória; o motor gasta 0,85 ms de processador por MB baixado; e a janela aberta não tira velocidade aos downloads.

## 0.9.28

**Novo: vídeos em streaming (HLS `.m3u8` e DASH `.mpd`) baixados pela própria app**, sem precisar do yt-dlp.
- Cola o link `.m3u8`/`.mpd` (ou deixa a extensão apanhá-lo numa página): a app lê as qualidades disponíveis e mostra uma linha por qualidade.
- As partes do vídeo vêm em paralelo, com as ligações das Configurações, e no fim são juntas num só ficheiro `.mp4`.
- Aguenta vídeo e áudio separados (com ffmpeg) e streams cifrados com AES-128.
- Pausar e continuar funciona: as partes já baixadas ficam guardadas.
- Transmissões ao vivo e vídeos com DRM não são suportados: a app avisa em vez de falhar.

## 0.9.27

**Novo: ver um vídeo (ou ouvir uma música) enquanto ainda baixa.** Botão direito no download → **▶ Ver enquanto baixa**.
- O download passa a vir por ordem, desde o início, e pede logo o fim do ficheiro: muitos MP4 têm lá o índice, e o leitor precisa dele para começar.
- Abre no **VLC**, se estiver instalado, ou no navegador. Começa assim que houver dados, e dá para avançar no vídeo: o leitor recebe cada parte assim que ela chega.
- Testado no Chromium a sério com um vídeo de 45 MB com o índice no fim: começou a tocar 2 s depois de o abrir, a meio do download.
- Precisa da integração com o navegador ligada (é por esse canal que o leitor lê da app).

**Novo: baixar o mesmo ficheiro de vários servidores ao mesmo tempo** (espelhos). Na janela "Adicionar" → **Outros servidores**: endereços do mesmo ficheiro noutros servidores.
- As ligações dividem-se por todos os servidores, o que ajuda quando um é lento.
- Antes de usar cada servidor, a app confirma que é o mesmo ficheiro: o mesmo tamanho, o envio por partes e os mesmos primeiros bytes. Também confere as junções durante o download.
- Um servidor que falhe ou tenha outro ficheiro é posto de lado e o download continua com os outros, sem recomeçar.
- Os detalhes mostram quantos servidores estão a ser usados.

## 0.9.26

**Novo: ordenar a fila.** Os primeiros da lista começam primeiro.
- Arrasta os downloads com o rato, ou usa o botão direito → **Ordem na fila** (Para o topo, Subir, Descer, Para o fim).
- Atalhos: Ctrl+↑, Ctrl+↓, Ctrl+Home e Ctrl+End. Vários selecionados mexem-se juntos.

**Novo: adicionar vários links de uma vez** (⚙ → Adicionar vários links, ou Ctrl+Shift+N).
- Cola uma lista, ou texto com links no meio.
- Ou usa um padrão: `ficheiro[001-100].zip`, `parte[a-e].rar` ou `[2024-2026]/[01-12].pdf`, com vários padrões combinados.
- Mostra quantos links encontrou; escolhe a pasta e a fila.

**Novo: modos de velocidade.**
- **Máxima** (sem limite), **Normal** (o limite das Configurações) ou **Baixa** (1024 KB/s e até 2 ligações por download, os dois ajustáveis: para jogar ou ver vídeos enquanto baixa).
- Um clique no ícone ao lado do relógio, em ⚙ → Modo de velocidade ou em Configurações → Velocidade.
- Muda logo a velocidade dos downloads a decorrer.

**Novo: ⚙ → Exportar relatório.** Um ficheiro de texto com a versão, as configurações principais, o estado de todos os downloads, o diagnóstico dos que falharam e os últimos eventos. Serve para mandar quando algo correr mal e não leva links completos, senhas nem cookies (só o nome dos sites).

- A procura de atualizações passa também pelo proxy escolhido na app (Tor).
- Teste longo no Windows: o CI corre agora 15 minutos de downloads com pausas, ligações que caem e servidores que param, à procura de ficheiros presos, threads e memória a acumular.

## 0.9.25

**Fluidez, peso e estabilidade (medido antes e depois):**
- **Lista de downloads muito mais leve.** Antes, a janela reescrevia todas as linhas duas vezes por segundo. Agora só atualiza o que mudou, e a categoria de cada download fica guardada em memória (até as regras mudarem).

  | Downloads na lista | Antes | Agora |
  |---|---|---|
  | 100 | 5,3 ms | 1,3 ms |
  | 1000 | 28 ms | 6,8 ms |
  | 3000 | 95 ms | 16,7 ms |

- **Instalação mais pequena:** ficam de fora partes do Python que a app nunca usa (editor IDLE, módulos de testes, instaladores do Python).
- **Medido e sem alterações necessárias:**
  - motor de download com 0,8 ms de processador por MB (mais de 1 GB/s numa rede local) e ~40 MB de memória a baixar;
  - janela aberta em 0,1–0,25 s, mesmo com 3000 downloads na lista;
  - 300 downloads seguidos: 0 falhados, sem fugas de memória, threads ou ficheiros abertos;
  - ficheiros reais da internet tão rápidos como uma ligação única, mesmo os pequenos.

## 0.9.24

Auditoria às versões 0.9.16–0.9.23: uma revisão de código independente encontrou 12 problemas. Estão todos corrigidos, cada um com um teste automático:
- **Velocidade:** um servidor que recusa ligações a mais com "429" (em vez de "503") deixava o download 2× mais lento. A app confundia-o com o caso do thinkbroadband (pedidos a mais). Agora distingue os dois: se as outras ligações continuam a receber, é um limite de ligações e a app aprende-o; se o servidor parou toda a gente, conta pedidos. Num teste: 72 s → 31 s.
- **Senhas em links** (`http://utilizador:senha@...`): ficavam em texto na lista de downloads e iam inteiras para os proxies HTTP. Agora ficam cifradas e nunca aparecem no link.
- **FTP:**
  - um "421 demasiadas ligações" no primeiro contacto deixava o download em "Conectando" para sempre;
  - uma ligação que caía a meio fazia falhar o download todo;
  - faltava a marca "veio da internet" do Windows e as ações no fim (antivírus, checksum, extrair...);
  - o progresso é agora gravado de forma segura contra cortes de energia.
- **Proxy:**
  - o grabber, o robots.txt e a instalação do ffmpeg não usavam o proxy escolhido na app (importante com o Tor);
  - a senha do proxy já não é enviada em Basic antes de o proxy a pedir.
- **ZIP:** um ficheiro com o índice danificado fazia falhar o download. Agora só não mostra o conteúdo.
- **Formulários:** se o endereço dado por um formulário expirar, a app não volta a enviar o formulário sozinha; diz para baixar outra vez no site.
- **ffmpeg:** se a instalação falhasse logo no início, ficava um ficheiro temporário preso.
- "Baixar no navegador" num download FTP dava erro. Agora explica que os navegadores já não baixam FTP.

Verificado que nada ficou mais lento: os 22 cenários do simulador dão o mesmo que na 0.9.17. O servidor tipo thinkbroadband dá 48,5 s, quando o máximo possível é 48 s, e o mesmo com ficheiros ZIP.

## 0.9.23

**Novo: o conteúdo de um ZIP aparece logo no início do download.**
- O índice de um ZIP fica no fim do ficheiro. Agora a app pede essa parte primeiro e mostra nos detalhes quantos ficheiros tem, quanto ocupa descompactado e os primeiros nomes, enquanto o resto ainda baixa.
- Vale também para .jar, .apk, .docx, .xlsx, .epub, .cbz e semelhantes, e para ficheiros ZIP de mais de 4 GB.
- Num teste com um ZIP de 9 MB, o conteúdo apareceu antes de metade do download.

**Capturar arquivos de um site (⚙ → Capturar...), mais completo:**
- Profundidade até 3 níveis.
- Filtros **Incluir** e **Excluir**, por exemplo `*.pdf` ou `*/thumbs/*`.
- Âmbito: **só este site** (o padrão), **só esta pasta e abaixo**, ou **qualquer site**.
- Cuidado com os sites: uma página de cada vez, com uma pequena pausa, e respeita o robots.txt. Pode desligar-se.
- Mostra o **tamanho** de cada ficheiro e o progresso da procura.

## 0.9.22

**Novo: downloads por FTP** (e FTPS), com retomada e várias ligações. Antes a app recusava links ftp://.
- Cola o link na app (ou "+"). Também funciona com utilizador e senha: `ftp://utilizador:senha@servidor/ficheiro`. A senha fica cifrada na lista.
- No navegador: botão direito no link → **Baixar com Flow Downloads**. Os navegadores já não abrem ftp://.
- Até 4 ligações. Se o servidor disser que são demais (421), a app usa menos em vez de falhar.
- Pausar e retomar continua de onde estava. Se o ficheiro mudou no servidor entretanto, começa de novo: nunca junta duas versões.
- Servidores sem retomada: uma ligação, do início.
- Extensão 0.9.14: recarregue-a em brave://extensions (↻).

**Novo: proxy próprio** (Configurações → Rede), como nos outros gestores de downloads:
- **O do Windows** (como até aqui), **nenhum**, **proxy HTTP** ou **proxy SOCKS5**, com utilizador e senha.
- Botão **"Usar o Tor Browser"**. No SOCKS5, o próprio proxy procura os nomes dos sites, por isso nada passa pelo DNS do computador.
- Lista de endereços sem proxy, por exemplo `localhost, *.lan`.
- Vale para os downloads e para os vídeos (yt-dlp).
- A senha fica cifrada nas configurações.

**Novo: autenticação Basic e Digest.**
- Nos sites: links com utilizador e senha, como `http://utilizador:senha@site/ficheiro`.
- Nos proxies HTTP: também se a ligação for HTTPS.
- O Digest funciona com MD5 e SHA-256, e renova a resposta sozinho quando o servidor a dá por expirada.
- Uma senha errada dá erro claro, sem ficar a tentar para sempre.

Testado com um proxy SOCKS5, um proxy HTTP e um site com Digest, todos de teste: em cada caso confirma-se que os dados passaram mesmo pelo proxy.

## 0.9.20

**Novo: várias filas, cada uma com o seu limite e o seu horário** (como no IDM). Exemplo: uma fila "Noturna" com 2 downloads de cada vez, das 2h às 7h, e a "Principal" sem horário.
- ⚙ → Filas, ou Configurações → Downloads → Filas: criar, renomear, apagar, "ao mesmo tempo" e horário de cada fila.
- Botão direito num download → **Mover para fila**. Os downloads de uma fila apagada voltam para a Principal.
- Cada fila só começa e para os seus próprios downloads. A ação "quando todos os downloads terminarem" continua no Agendador da Principal.
- Há também uma coluna **Fila** na lista: para a mostrar, ⚙ → Colunas → Fila.

**Novo: verificação das junções** (ideia vista no IDM, escrita de raiz para o Flow).
- Cada pedido começa 64 bytes antes do ponto onde continua e confirma que esses bytes são iguais aos que já estão guardados.
- Se o ficheiro foi trocado no servidor (por exemplo, enquanto estava em pausa), a app recomeça com a versão nova em vez de juntar as duas.
- Antes isto só era garantido quando o servidor dava a versão (ETag/Last-Modified). Num teste sem essa informação, a versão antiga juntava as duas versões num só ficheiro.
- Na bateria de 86 servidores problemáticos: 74 passam (eram 73).

## 0.9.19

**Novo: downloads gerados por formulários** (exportações, relatórios, alguns sites de alojamento de ficheiros). Antes ficavam sempre com o navegador.
- A extensão guarda o que o formulário enviou e a app envia exatamente o mesmo pedido: os campos, o tipo e a origem.
- Se o formulário leva a um endereço normal, a app baixa esse endereço com várias ligações, sem enviar o formulário outra vez.
- Se o ficheiro vem na própria resposta do formulário, a app usa uma só ligação. Repetir o formulário para pedir partes podia gerar outro ficheiro ou repetir uma ação.
- Ficam com o navegador, como antes: formulários com ficheiros anexados (multipart), formulários acima de 1 MB e janelas privadas.
- O conteúdo do formulário fica cifrado na lista de downloads, como os cookies, e é apagado quando o download termina. Não aparece no "Copiar diagnóstico".
- Extensão 0.9.13: recarregue-a em brave://extensions (↻).

**Corrigido (Windows):** quando algo corria mal a meio de um download, o ficheiro .part ficava aberto. No Windows isso trancava-o, e o fim desse download (ou de quando fosse retomado) dava "Sem permissão para gravar". Agora o ficheiro é sempre fechado. Encontrado pelos testes automáticos no Windows.

**Corrigido:** "Retomar" clicado logo a seguir a "Pausar" era ignorado. Nesse instante a app ainda está a guardar o estado do download. Na janela de progresso, o botão também demorava a passar de "Pausar" a "Retomar".

## 0.9.18

**Novo: a app instala o ffmpeg sozinha.** Sem ele o YouTube fica em 360p e não há conversão para MP3. Antes era preciso instalá-lo à mão (winget).
- Na janela de vídeos aparece o botão **"Instalar ffmpeg (≈ 200 MB)"**, com o progresso. No fim, a lista de qualidades volta a aparecer, já com 1080p ou mais.
- Também em Configurações → Atualizações → Vídeos: instalar, atualizar ou remover.
- Vem das versões oficiais para Windows do projeto FFmpeg-Builds e é conferido com o SHA-256 publicado com elas: se não conferir, nada é guardado. Da transferência só se guardam o ffmpeg.exe e o ffprobe.exe, na pasta da app. Não precisa de administrador nem muda o PATH do Windows.

## 0.9.17

**Thinkbroadband: a causa real, encontrada com o "Copiar diagnóstico"**
- O servidor não conta as ligações, conta os **pedidos**. Ao fim de ~120 pedidos responde "429 Too Many Requests" e deixa de enviar durante ~75 s. A app fazia um pedido a cada ~2 s por ligação: 257 pedidos em 3 GB, duas paragens longas.
- Agora cada pedido traz muito mais dados (~15 s por ligação, até 256 MB), como fazem os outros gestores de downloads. No simulador que imita esse servidor (3 GB a 62,5 MB/s): de 139 s, com uma paragem de 75 s, para 48,5 s sem paragens (o máximo possível é 48 s). Com "Mostrar também na lista do navegador" ligado: de 155 s para 48,8 s; 5 GB em 82,6 s (máximo possível: 82 s).
- Se um servidor responder 429 na mesma, a app passa a pedir o pedaço inteiro de cada ligação, não abre nem reabre ligações enquanto o servidor está bloqueado (cada uma era mais um pedido) e espera mais antes de tentar de novo. Lembra-se desse servidor para os downloads seguintes.
- Corrigido: ao substituir várias ligações presas ao mesmo tempo, a app chegava a 11 ligações com o máximo em 8.
- O diagnóstico mostra também se o download estava na lista do navegador.
- Testes novos: servidor que responde 429 ao passar de N pedidos (com e sem a lista do navegador), e memória do servidor.

## 0.9.16

**Thinkbroadband (e servidores parecidos): parava, voltava e parava outra vez**
- As ligações presas que a app substituía ficavam abertas no servidor até acordarem (viu-se 15 ligações abertas com o máximo em 8). Agora são fechadas no momento em que são substituídas, e a app nunca passa do máximo de ligações.
- Depois de uma paragem, cada ligação pede o seu pedaço inteiro de uma vez, em vez de muitos pedidos seguidos (muitos pedidos parecem um robô a alguns servidores, que param toda a gente). A app lembra-se disso para esse servidor durante 6 horas. Num servidor de teste que castiga quem faz muitos pedidos: 49,5 s com 3 paragens → 23 s com 1.
- Dois testes automáticos novos: um servidor que só serve as ligações mais antigas, e um servidor que castiga muitos pedidos.

**Novo: "Copiar diagnóstico"** (botão direito num download). Copia o que aconteceu no download segundo a segundo: velocidade, ligações abertas e a receber, pedidos, paragens, ligações substituídas e erros. Não inclui o link nem os cookies, só o nome do servidor. Serve para colar numa mensagem quando um download se porta mal.

**Novo: Configurações → Downloads → "Ligações por download"**. Antes só se mudava na janela "+".

## 0.9.15

- Corrigido: num servidor que só aceita poucas ligações, a app às vezes voltava logo ao número de ligações que o tinha feito parar (e o download andava aos soluços). Duas causas: numa paragem abriam-se várias ligações de teste em vez de uma, e a paragem era anotada depois de outra regra já ter reaberto todas as ligações. Também passam a fechar-se as ligações presas que já tinham sido substituídas.
- Configurações → Navegador: o texto da opção "Mostrar também na lista do navegador" ficava cortado na janela. Encurtado, e um teste novo verifica em todas as páginas das Configurações que nenhum texto passa da borda.

## 0.9.14

- Corrigido: em servidores que param cada resposta a meio (e obrigam a pedir de novo), a 0.9.11 tinha ficado 8 vezes mais lenta (43 s → 5 min num teste). A app voltou a esperar 6 s (em vez de 4) antes de concluir que o servidor parou toda a gente; os servidores com limite de ligações (thinkbroadband) continuam a terminar igual.
- Bateria de 86 servidores problemáticos repetida com o motor novo: 73 passam (2 mais do que antes); os restantes são servidores que mentem sobre o ficheiro, onde o certo é dar erro.

## 0.9.13

- **A internet cai durante minutos: o download já não pára.** Antes, se o servidor ou a internet ficassem inacessíveis (sem rede, router a reiniciar) mais de ~2,5 minutos, o download acabava em "Erro: Falha na conexão" e não continuava quando a ligação voltava. Agora a app continua a tentar (de 30 em 30 s, até 30 minutos sem receber nada) e mostra "sem ligação ao servidor: a tentar de novo"; quando a ligação volta, continua de onde estava. O mesmo ao retomar downloads quando o PC liga antes de o Wi-Fi estar pronto.
- **SourceForge e outros sites com verificação de robôs**: links colados na app davam "HTTP 403". A app apresentava-se com um nome de navegador sem ser um navegador, e esses sites recusam isso. Agora, se o primeiro pedido for recusado, a app apresenta-se com o seu próprio nome (FlowDownloads) e o download funciona. Downloads vindos do Brave continuam a usar a identidade do Brave.
- Testado com ficheiros reais (GitHub, PyPI, npm, SourceForge): todos completos e iguais ao original. Num ficheiro de 906 MB num servidor rápido, a app foi tão rápida como uma ligação única.

## 0.9.12

Correções encontradas numa revisão de código às versões 0.9.10 e 0.9.11:
- Com a opção "Mostrar os downloads também na lista do navegador" desligada: se a app reiniciasse a meio, o navegador podia voltar a baixar o mesmo ficheiro (duas cópias). E a opção não era respeitada com "Perguntar antes de baixar" ligado, nem ao continuar um download repetido.
- Uma paragem curta (por exemplo uma falha de Wi-Fi) deixava o resto de um download longo sem a ajuda do fim (a espera aos 99% podia voltar). O cuidado extra depois de uma paragem dura agora só 90 segundos.
- Ao fechar ligações a mais numa paragem, a app podia fechar justamente a que estava a receber. Já não.
- Janela da extensão: dois downloads anotados ao mesmo tempo já não se apagam um ao outro na lista dos últimos 5. Extensão 0.9.12: recarregue-a em brave://extensions (↻).
- Teste de resistência: 300 downloads seguidos, 0 falhados, memória estável.

## 0.9.11

**Downloads que não param**
- Servidores que só aceitam poucas ligações (como o thinkbroadband): já não ficam presos no fim. Antes, perto do fim, a app cortava e reabria todas as ligações ao mesmo tempo, o servidor via ligações a mais por um instante e parava toda a gente outra vez - e assim por minutos. Agora, num servidor que já parou uma vez, cada ligação espera um instante antes de reabrir, e o fim do download é tratado como o resto. Num simulador desse servidor: 2 min 34 s antes, 33 s agora.
- A app percebe mais depressa que o servidor parou toda a gente (4 s em vez de 6) e fecha as ligações a mais logo a seguir.
- Fim do download: deixou de partir o que falta em pedaços minúsculos (cada um custava um pedido novo); uma ligação lenta continua a ser ajudada (ideia do Gopeed, reescrita por nós).
- Comparado lado a lado com a 0.9.10 em servidores rápidos, lentos, que castigam ou com quedas: a mesma velocidade.

**Navegador**
- Nova opção em Configurações → Navegador: **"Mostrar os downloads também na lista do navegador"**. Desligada, a app guarda o ficheiro ela própria (como o IDM): o disco só o grava uma vez e o navegador não pergunta uma segunda vez onde guardar. Extensão 0.9.11: recarregue-a em brave://extensions (↻).
- Correção: com "Perguntar onde guardar cada ficheiro" ligado no Brave, a segunda janela "Salvar como" continuava a aparecer (o Brave pergunta sempre, mesmo quando a extensão pede para não perguntar). Desligue essa opção do Brave, ou a nova opção acima.
- A janela da extensão mostra os **últimos 5 downloads** e o que aconteceu a cada um.
- Downloads pedidos por outras extensões ficam sempre com o navegador.

## 0.9.10

- **Corrigido: download parado a 0 B/s em servidores que só aceitam poucas ligações** (visto no thinkbroadband: "o servidor parou: 4 ligações" e 13 ligações abertas, para sempre). Esses servidores só voltam a enviar quando o número de ligações abertas desce, e a app ficava à espera que as ligações acordassem. Agora, se a paragem durar mais de 2 segundos, a app fecha as ligações a mais e o servidor volta a enviar. Depois de um servidor parar uma vez, a app nunca mais passa do número que ele aceitou nesse download, nem para acabar as últimas partes.

## 0.9.9

- **Ficheiros grandes arrancam mais depressa.** Num download que aparece na lista do Brave, as ligações novas pediam ao início blocos muito pequenos e demoravam a ganhar velocidade (visto: um ficheiro de 5 GB começava a ~6 MB/s e ficava 16 s atrás do Brave). Agora pedem blocos do tamanho certo desde o início, e os ficheiros grandes começam com 8 ligações em vez de 4.
- **A app diz porque não ficou com um ficheiro grande.** Quando um ficheiro com mais de 20 MB fica com o navegador por o tipo não estar na lista (ou o site estar ignorado), aparece um aviso a dizer porquê e como mudar. Extensão 0.9.9: recarregue-a em brave://extensions (↻).

## 0.9.8

- **O Brave já não pergunta duas vezes onde guardar.** Com a opção do Brave "Perguntar onde guardar cada ficheiro" ligada, aparecia uma segunda janela "Salvar como" quando a app ficava com o download. Agora só aparece a do Brave, e o ficheiro fica com o nome que escolheu nela. Extensão 0.9.8: recarregue-a em brave://extensions (↻).
- **A app já não fica lenta num site durante um mês** depois de um download em que o servidor parou. Quando um servidor parava várias vezes, a app passava a usar menos ligações com ele durante 30 dias, e os downloads seguintes desse site ficavam mais lentos do que no navegador. Agora isso dura só algumas horas. O limite que o próprio servidor impõe (quando recusa mais ligações) continua a ser respeitado.

## 0.9.7

- **Ficheiros de tipos pouco comuns já vão para a app.** Um ficheiro com uma extensão que não está na lista (".dat", ".vhdx", ".pak"...) mas que o site envia como "ficheiro para guardar" ficava com o navegador (visto: o ficheiro de 5 GB do testfile.org, "testfile.org-5GB.dat"). Agora a app fica com ele. Os tipos que tirou da lista continuam com o navegador, e ficheiros pequenos do dia a dia (texto, imagens, legendas) também.

## 0.9.6

- **Já não cria pastas vazias** ("Compactados", "Vídeos"...) quando o download aparece na lista do Brave: o ficheiro vai para a pasta do navegador e a app já não cria a pasta da categoria.
- Quando a app **não fica com um download** e o deixa ao navegador (o site recusou a app, falta de espaço...), aparece um **aviso a dizer porquê**. Antes o navegador simplesmente continuava e não se sabia o que tinha acontecido.

## 0.9.5

Testes a fundo: o motor contra 86 tipos de servidor, todos os botões e janelas da app, 300 downloads seguidos, e o Brave com 8 downloads ao mesmo tempo. 23 erros corrigidos, cada um com um teste.

**Downloads**
- Um ficheiro **cortado a meio** (servidores sem partes) já não é dado como concluído: a app tenta de novo do início (3 vezes) e, se não conseguir, diz porquê.
- Servidores que respondem com **outra parte** do ficheiro, ou que o **substituem a meio** (outro tamanho), já não produzem ficheiros misturados.
- Uma resposta que acaba sem dados já não faz a app repetir o pedido milhares de vezes por segundo.
- Ficheiros vazios (0 bytes) em servidores como o Amazon S3; ficheiros comprimidos pelo servidor (gzip) são desempacotados.
- Retomar num servidor que limita ligações já não dá "o link deixou de funcionar".
- Downloads começados ao mesmo tempo com o **mesmo nome** já não escrevem no mesmo ficheiro.
- Nomes com ";" ou aspas (Content-Disposition) ficam certos.

**Brave**
- Se o Brave parar a extensão enquanto ela espera pela app, o download do Brave **já não fica parado para sempre** (a extensão acorda sozinha de 30 em 30 s). Extensão 0.9.5: recarregue-a em brave://extensions (↻).

**Janela**
- Uma categoria com o nome de outra já existente **impedia a janela de abrir**: agora é recusada (e listas antigas com nomes repetidos voltam a abrir).
- "Baixar no navegador" num download concluído **apagava o ficheiro**; "Atualizar link" baixava-o de novo. Corrigido.
- Cada abertura e fecho da janela deixava ~2 MB presos na memória.
- O botão de um download **em fila** não fazia nada: agora "Começar já".
- "Marcar ficheiros como vindos da internet" passa a valer logo, sem reiniciar.
- Avisos para checksum mal escrito, limites por site inválidos, profundidade inválida, dias do agendador; avisos à frente da janela certa; "Abrir" e "Abrir pasta" dizem quando o ficheiro ou a pasta já não existem; caixas de texto mudam de cor com o tema; janela das categorias com o botão Guardar visível.

**Ficheiros e pedidos estranhos** (testados com milhares de entradas malformadas)
- Um pedido malformado vindo do próprio computador **fechava a app em segundo plano**: agora é recusado e a app continua.
- Um ficheiro de configurações ou a lista de downloads **danificados** (editados à mão, falha do disco) **impediam a app de abrir** ou eram **apagados sem aviso**: agora a app abre sempre, cada valor estranho volta ao normal, e o ficheiro danificado fica guardado ao lado (`.bad`). Uma lista com lixo no fim é recuperada inteira.
- "Procurar atualizações" e "Atualizar suporte a vídeos" **ficavam presos** em "A procurar..." com certas respostas do servidor: agora dizem sempre o que aconteceu.
- Uma memória de servidores danificada fazia **todos os downloads falharem**; agora é ignorada.
- "Não capturar neste site" só aceita nomes de sites reais (antes "*" desligava a captura de tudo).
- No modo Brave: ficheiros vazios e pedidos repetidos depois do fim já não confundem o navegador; downloads visíveis no navegador acompanham melhor o progresso da app.

## 0.9.4

- **Corrigido: velocidade a 0 com as ligações a subir (visto: 8 → 21) e downloads mais lentos do que o navegador.** Quando o servidor (ou a internet) parava todas as ligações, a app lia a queda como "precisa de mais ligações", e ao cortar e reabrir as ligações paradas abria ainda mais no servidor. Alguns servidores e routers castigam isso, e o download ficava preso. Agora:
  - numa paragem geral a app **espera** com as ligações que tem: não abre, não corta e não divide trabalho;
  - usa **metade das ligações** durante 90 s e, se o servidor voltar a parar no mesmo download, lembra-se disso para a próxima vez;
  - nunca aumenta as ligações com a velocidade perto de 0.
  Num servidor que castiga ligações a mais: antes não terminava (40 ligações abertas); agora termina com 4.

## 0.9.3

Revisão completa da app (três análises do código + medições). Cada correção tem um teste que falhava antes.

- **Segurança:** um site podia enviar downloads para a app (pedidos com origem "null"). Agora só a nossa extensão.
- **A lista de downloads já não se perde:** duas gravações ao mesmo tempo podiam estragar o ficheiro e, ao abrir, a lista ficava vazia. As configurações também passam a ser gravadas de forma segura e logo que mudam.
- **Nunca duas cópias da app a correr ao mesmo tempo** (escreviam os mesmos ficheiros).
- **Pausar é imediato** (podia demorar 30 s).
- **Downloads do Brave com a fila cheia** começam logo e nunca se perdem; a extensão aguenta ser reiniciada pelo Brave a meio, e se a app demorar, o Brave nunca fica com o download parado para sempre.
- **Mais rápido no modo Brave:** as primeiras ligações arrancam todas de uma vez; ~1 s ganho num servidor longe, ~30% menos pedidos. A app reage em 0,1 s a um download novo com a janela aberta.
- **Windows:** ficheiro temporário "esparso" (sem encher de zeros), menos escritas forçadas no disco, IPv6 avariado já não atrasa 30 s, cópias temporárias apagadas mesmo quando o Windows as segura, nomes como CON/NUL tratados.
- **Novo botão "Baixar no navegador"** para sites que recusam a app; "Atualizar link" funciona com o download a correr.
- **Comando ao terminar:** nomes com "&" já não correm comandos; ficheiros extraídos de um zip mantêm a marca "veio da internet"; o ficheiro guardado pelo Brave recebe a marca com o site verdadeiro.
- **Agendador** não falha a hora se o PC estava a dormir (até 15 min); vídeos com o mesmo título não se substituem; ficheiros sem tamanho aparecem logo no Brave; o aviso "concluído" só aparece quando o Brave já tem o ficheiro.
- **Linha de comando:** Ctrl+C e repetir o comando continua mesmo de onde parou.
- **Desinstalar** pergunta se apaga também a lista e as configurações; atualizações apagam os ficheiros antigos.
- O FTP deixou de ser anunciado (nunca funcionou): esses links ficam com o navegador.
- Extensão 0.9.3: recarregue-a em brave://extensions (botão ↻) depois de atualizar a app.

## 0.9.2

- **Quanto demorou:** o painel de um download concluído mostra o tempo que levou, quando chegou o primeiro byte e a velocidade média e máxima; durante o download, a velocidade máxima também aparece. Útil para comparar com o navegador.
- Ligações a 0 B/s: também quando as ligações novas nunca chegam a receber nada, a app já não abre mais (ficam no máximo escolhido + 2).

## 0.9.1

- **Corrigido: centenas de ligações a 0 B/s.** Quando o servidor (ou a internet) parava de enviar para todas as ligações ao mesmo tempo, a app abria uma ligação nova por cada parte parada; as novas também paravam, e o número dobrava a cada poucos segundos (visto: 280, depois 400). Agora, numa paragem geral, a app só volta a ligar as que já tem (esperando cada vez mais); e nunca passa do máximo escolhido + 2 (mais as paradas que ainda estão a fechar). Num teste com 45 s sem dados: antes 101 ligações abertas no servidor e a subir; agora no máximo 17, e o download continua quando o servidor volta.

## 0.9.0

- **Visual novo, só preto e branco** (claro ou escuro). O botão **◐** troca num clique; **Automático** segue o Windows.
- **Painel de detalhes** à direita: o download escolhido com velocidade, tempo que falta, ligações e o **mapa das partes** (o que cada ligação já baixou). Botões conforme o estado: Pausar, Retomar, Abrir, Tentar de novo.
- **Erros explicados**: o painel diz o que aconteceu e o que fazer. Novo **Atualizar link** para links que expiraram: o download continua de onde parou.
- **Botão ⚙** no lugar da barra de menus, e uma janela de **Configurações** (Ctrl+,) com tudo por secções: Aparência, Downloads, Velocidade, Navegador, Sistema, Atualizações.
- Filtros na barra lateral ou em botões por cima da lista; campo do link com dica; menos colunas por defeito (o resto está no painel).

## 0.8.0

- **Ícone ao lado do relógio do Windows:** mostra os downloads e a velocidade ao passar o rato; duplo clique abre a app; botão direito: pausar tudo, retomar tudo, ligar/desligar o limite de velocidade, sair. Aviso do Windows quando um download termina ou falha.
- **Vídeos e áudios desta página** no menu da extensão: lista o que a página tocou ou carregou (ficheiros e transmissões), com "Baixar" em cada um, e "Escolher qualidade" para a página. Sem botões por cima dos vídeos.
- **Atualizações:** Ajuda → Procurar atualizações (e uma verificação por dia). A versão nova é verificada com o SHA-256 publicado e instalada sozinha; a app volta a abrir.
- **Mais rápido em servidores com vários endereços** (CDNs): as ligações espalham-se por eles.
- **Fim mais rápido:** o pedaço de uma ligação presa passa logo para outra; o download termina assim que chegam todos os bytes.
- O navegador abre a app quando ela está fechada; Alt+clique deixa o download com o navegador; checksum; ações ao terminar (antivírus, extrair zip, comando, abrir); suspender o PC no fim; o PC não adormece a meio; marca "veio da internet"; disco cheio tratado com uma mensagem clara.

## 0.7.0

- O navegador abre o Flow Downloads quando está fechado; memória por servidor; limites por site; checksum; ações ao terminar; PC acordado; marca "veio da internet"; suporte a vídeos atualizável.

## 0.6.0

- Nunca pior do que o navegador sozinho: o download do navegador fica em pausa e só é trocado quando a app o está mesmo a receber; links que só servem uma vez, páginas de proteção e sites com Cloudflare.
