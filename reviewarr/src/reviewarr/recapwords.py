"""0.9.1 Words too common to be the word of the year (recap.py), five letters or more, in the languages reviews are most
often written in; and the words every review has (movie, episode, character...)."""
COMMON = frozenset("""
about above across actor actors actress after again against almost alone along already also although always among another anything around audience away back because become becomes been before
behind being below best better between beyond both bring brings came cannot character characters cinema come comes completely could couldn definitely despite didn different director does doesn doing done
during each either else ending enough entire episode episodes especially even ever every everyone everything exactly expected feel feeling feels felt film films finale finally find finds first following
found from full gets give given gives going good great half hard hasn have having here herself himself however instead into itself just keep keeps kind knew know known last later least leave leaves less like
little long look looks made make makes making many maybe might minutes moment moments more most mostly movie movies much must myself never next nothing often once only other others ourselves over part parts people perhaps
performance place plays plot point quite rather really remain review right same scene scenes screen season seasons second seem seems seen sense series several shall should shouldn show shows simply since small some
someone something sometimes somewhat soon start starts still stories story such sure take takes than that their them themselves then there these they thing things think this those though three through throughout
time times together told took toward towards truly turns under until upon used using usually very viewer viewers want wants wasn watch watched watching well went were what when where whether which while whole whose will
with within without work works world would wouldn years young your yourself
abbastanza alcune alcuni allora almeno altra altre altri altro anche ancora anime appena attore attori attraverso avere aveva bella bello bene bisogna buona buono certo chiunque come comunque così cosa cose
davvero dalla dalle dallo debole degli della delle dello dentro deve dopo dove durante ecco episodi episodio erano essere fanno fare fatto film fino finale forse forte gente gioco giorni grande grandi guardare
insieme invece loro lungo mano meglio meno mentre modo molta molte molti molto momenti momento mondo nella nelle nello nessuno niente nostra nostro nulla ogni ognuno oltre oppure parte perché
perche però persona personaggi personaggio persone più piuttosto poco poiché possono prima primo proprio quale quali qualche qualcosa quando quanto quasi quella quelle quelli quello questa queste questi
questo quindi regia regista resta riesce rimane scena scene secondo sempre sembra senza serie siamo solo sono soprattutto sotto spesso stagione stagioni stata state stati stato stessa stesso storia storie sulla sulle
tanta tante tanti tanto tempo troppo trama tutta tutte tutti tutto uno vedere veramente verso viene visto vita volta volte vostra
aber alle alles also andere auch beim dann dass diese dieser dieses doch durch eine einem einen einer eines etwas folge folgen ganz geht geschichte gibt habe haben hier immer jetzt kann kein keine macht mehr nach
nicht nichts noch oder ohne schon sehr sein seine sich sind staffel über unter viel wenn werden wieder wird wirklich wurde zwar zwischen
ainsi alors après aussi autre autres avant avec avoir beaucoup cette ceux chaque comme dans deux donc elle elles encore entre était être faire fait histoire leur leurs mais même moins notre nous parce
pendant personnage personnages peut plus pour pourquoi quand quelque saison sans sera sont sous toujours tous tout toute toutes très trop vous vraiment
algo ahora antes aunque cada casi cuando desde donde ella ellos entre episodio esta estaba están este esto hace hacer hasta historia mejor menos mientras mucho muchos muy nada nunca otra otro para pero
película personaje personajes personas poco porque puede quien realmente siempre sino sobre solo también tan tanto temporada tiene todo todos toda todas unos vida
""".split())
