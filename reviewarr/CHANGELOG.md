# Changelog

Versions 0.x are beta. 1.0.0 will be the first stable release.

## 0.9.9 · Not released yet

### Better
- **My reviews**: every review is a cinema ticket, with your rating and the day on the stub. At most three in a row, with more room. On smaller screens the stub and the cover are narrower and leave their room to the text, and there is always a free line above the marks.
- **The page of a review** looks like the page of a magazine: a larger title, a large first letter, and your rating with its day as a stamp.
- **Home**: the headings are a little larger.
- **Recently added** on Home (it was *New since the last scan*) always shows the last titles that reached the library, the newest first. They no longer leave the row once opened.
- **Review assistant**: your instructions can be up to 12,000 characters (they were cut at 4,000) and your impressions up to 5,000. A count shows how much you used, and nothing is cut without telling you. The chat opens with the prompt already written also when it is long.
- **Calendar**: a month shows only its own weeks, and the days of the other months are faded, with the name of their month. The days of the week are written in full, and they and the numbers are centred.
- **To review** on the phone and the tablet has the layout of the Library: a search, the groups in one row, and sorting, views and cover size under *Filters*. The search is on the computer too.
- **To review** and **My reviews** have the *Filters* button of the Library, at the right: *Rated* and *With notes* in the first, *Not posted* and *With notes* in the second. They work together with movies, shows and anime, and the ones in use are listed under the row.
- **To review** shows every title, with *Show more* after the first 600 (the oldest were left out without a word).
- **About you** in Stats: up to 21 new curiosities (the director and the actor you watch most, shows on hold, a year ago today, your hidden gem...), all shorter, in smaller cards.
- **Stats on the phone**: *Hot takes* shows the whole title where it fits, and the numbers of *Watch time* are in one row.
- **Settings**: *Posted on marks* moved to *Profile & look*, with the other marks. Every switch has the same look, in the accent colour you chose.
- **Custom filters**: *Release date*, and dates that count back from today (*in the last 12 months*, *more than 2 years ago*), for lists that change by themselves. *Year*, your rating and the other whole numbers can be asked exactly (*Year is 2026*).
- **This month** on Home: under each figure is the whole of the previous month, and a green number appears once you have passed it (it compared the same days, in red at the start of every month).
- **Stats**, in the current year: the circles compare with all of last year or with the same days of it, as you choose above them. The last three years have their own pill, the others are under *Earlier*.
- **Streak** in Stats: a year counts only its own days, so on 1 January the new year starts from zero (it carried on with the days of December), and a past year shows its longest streak. *All time* has the one that goes on across the years.
- **Several reviews of one title**: the card melts into the page, so they read as a single one; the cards behind rise under the mouse until their day, rating and title can be read. Each has its own *Posted on* marks (marking an older one changed the newest), and *Review on…* copies and marks the review you are looking at.
- **Following**, while you follow nothing, says what you can follow and where to find it. A title with up to three ratings shows them in one row.
- **Coming up** on a day with nothing has a sentence of its own, and a button that opens the next day with something.
- **Search** finds the directors and the actors of your library too, with their photo: one press opens their page.
- **Importing reviews on the phone**: the columns of the file stay inside the screen. **Media hub on the phone**: each request says where it stands, and the number beside a section is its own.
- **Small things**: the number beside *To review* is there whatever page you open first. On the phone *Activity* in Stats opens on today. The pages that wait for Radarr, Sonarr or TMDB say so, and a page that lost one of its files on the way opens itself again. The keyboard shows where it is in your accent colour.
- **The small calendar** keeps its size from month to month, so its arrows stay under the mouse.
- **Faster**: Home and the pages with many titles open sooner on a big library, My reviews downloads much less, and an open page asks the server for new covers only when some are on their way.
- **Browser tabs** have the name of the page or of the title, so several open tabs and the history can be told apart.
- **Settings**: dates and times are written like everywhere else.
- **My lists** in Media hub, with no list linked yet: the form is at the left and wide enough to read its fields.
- **Cut titles and names** say themselves whole under the mouse, on every page.
- **Back** in the browser on a computer closes the window or the menu that was open on the page you leave.
- Updated components.

### Fixed
- **Year in review** in the Diary did not open when no title had been opened yet.
- **Pages with odd answers**: when TMDB, Radarr or Sonarr leave a piece out (an actor with no name, a date missing), the page shows the rest in place of an error.
- **A button pressed twice** quickly sends one change, in the whole app.
- **On the phone**: long titles in the Calendar, long folders in *My lists*, in the requests and in the permissions of a user no longer go past the edge of the screen; *What works here* in Integrations uses the whole width; the day and the week of the Calendar are written in full.
- **Scans of the library**: when somebody finishes a title, Reviewarr updates only that title (with its season and show) and the watched marks of who watched it. Before, each finished title started a scan of the whole library. A whole scan still runs on your schedule, by hand, and once when the title watched is not in the library yet. *Scan history* says what started each scan.
- **Cast** and **More like this** on a title page say when they could not be read, with *Try again* (their place stayed empty).
- **Review buttons** in Settings: a change that could not be saved says so and goes back (the message was hidden in a closed form).
- **Save review** no longer waits for your media servers: the review is saved at once and its rating follows (a server that was asleep kept it waiting, with no sign that it was working).
- **People and collections**: opening one right after another no longer mixes them (the second person could get the filmography and *Follow* of the first).
- **Collections** that could not be read say so, with *Try again*, in place of "none yet".
- **Windows** closed while they were still asking (linking an account, importing people, adding to Radarr or Sonarr, a new Discover row) no longer open again by themselves.
- **Add to Radarr / Sonarr**: only the last search is shown, and a title picked in an earlier one is not added.
- **Links to Settings** open on the part they are about: *Manage review buttons* goes to the review buttons, *change country* to your country, and so on.
- **Spotlight**: going from *Headlines* to *Lists* while the headlines load no longer brings them back. Feeds switched quickly are all kept, and a feed you are adding stays written.
- **Settings**: a save that takes a while no longer draws its section over the one you opened meanwhile. A switch or a choice that could not be saved goes back to what is saved. The refusal of a service is said also when its window is closed.
- **Changing a password**, or choosing the first one of a new user, asks for it twice. *Sign-in & security* says when it could not be read (it looked as if two-factor authentication were off).
- **Radarr and Sonarr**: while they do not answer, saving a user's requests or the default options keeps the quality and the folder (they were lost).
- **Title page**: *Mark watched*, a match or a move that ends late no longer closes the review you are writing or draws over another page. *Move to Movies* and *Move to Anime* show the change at once, and can always be undone.
- **Following**, **Notifications**, **Review buttons** and the words of the **Diary**: choices pressed quickly one after the other are all kept (the second undid the first).
- **Library care**: a rule about a user who is no longer here says so and asks you to choose another (opened and saved, it passed to the first user of the list).
- **Fix match** saves only the title it shows: another address is looked up first.
- **Searches** in Discover, *Fix match* and MyAnimeList, and the periods of *Media hub*, always show the answer to the last thing you asked.
- **Settings**: a channel, an address or a number you are writing stays when another part of the page changes.
- **Event log**: the search no longer repeats letters while you type.
- **Media hub**: an answer that arrives late no longer brings you back from another page, and a section that could not be read has *Try again*. *Approve all* uses the quality picked in each card and asks first. The small window of *Decline* stays inside the screen and open while you write.
- **My lists**: changing a list while Radarr or Sonarr does not answer keeps its quality and folder (they went back to the default).
- **Imports**: one lost answer no longer goes back to *Choose a file*, so the columns and the titles you wrote stay. With *Choose one by one* the button counts what really comes in, and the last choice says so. A column called *Title of review* is recognised.
- **Diary** and the **introduction** say when your stickers or the settings could not be read, with *Try again*.
- **Jellyfin**: a key without administrator rights works too, with the libraries its user can see (it said that the key was refused). The connection test also tries the libraries. Thanks to @junaidk for the report.
- **Stats** has the pill of the new year from the first of January, before the first title watched. With one or two plays in a year it no longer says what you do *the most*, and *this year* is no longer written on the page of another year.
- **Library**: the pill of the titles you added is called *Added by hand* (it was *Only these*, and *Manual* on the phone).
- **Custom filters**: *Quick notes has no value* finds the titles without notes, and Back in the browser closes the window of the filter. On the phone its buttons are in order.
- **To review** in a small window keeps Sort beside the search.
- **Media hub**: *Pending* and *Stats* stay in the menu when the server misses one answer.
- **After an update** the first page no longer stays on *Loading*: Reviewarr compared the whole viewing history with itself before showing it, which took minutes with years of plays. It now takes under a second, in the background. Home opens at once, and *Coming up* fills in when Radarr, Sonarr and TMDB have answered. A page that takes more than 12 seconds offers a button to open it again.
- **Viewing history**: with many plays, a sync no longer keeps the history busy for the other pages.
- **With notes** in *My reviews* stays when the ✎ marks are turned off in Settings.
- **Two devices**: tags, custom filters of the library, review sites, feeds and the words of the Diary keep what was added on the other device. For the instructions of the assistant Reviewarr asks which text to keep.
- **Review assistant**: instructions you typed and did not save are still there when you come back.
- **Spotlight**: when your feeds could not be read, adding one no longer removes the others.
- **Reviews** that start with a quotation mark have the large first letter too.
- **Notifications**: the page goes on working when the server does not answer after a test, what you typed for a new channel stays, and a long error no longer goes past the edge on the phone.
- *Everything is in order*, *No plays here yet* and similar lines no longer show when the server did not answer.
- Pressing *Save* twice no longer makes two channels or two filters.
- **Imports**: one lost answer no longer shows an import still running as finished, and the choices made in the introduction stay when it could not start.
- **Settings**: *Delete from title pages* and *Detailed log* no longer look off when their state could not be read.
- **Small screens**: long folders and titles stay inside the page in Settings and in *Library sync*.
- **Quick notes**: a note open on two devices is never written over: both texts are kept.
- **Comments**: what you are writing is still there when you come back to the review.
- Following a whole saga, and the other changes made with one click, say so when they could not be saved.
- **Reviews and quick notes**: what you write while the server does not answer is no longer lost. The editor says *Not saved yet, trying again…*, it is saved by itself as soon as possible, and closing the tab asks first.
- **The same review on two devices**: a review or a draft left open on one device no longer replaces a newer one written on another. Reviewarr shows the newer text and asks which one to keep.
- **Diary**: a page you arranged while the server does not answer is saved by itself as soon as possible. The same for the views and orders you pick.
- Title pages open again after the server did not answer once, without reloading.
- The sign-in box no longer stays empty now and then.
- The search, the bell, a person's filmography and your devices say when they could not be read, instead of looking empty.
- **Diary**: a long title ends at a whole word.
- A page that cannot be opened says so, with *Try again*, instead of loading for ever or looking empty (*0 reviews*, *not in your library any more*) while the server does not answer.
- **Stats** says where the viewing history really comes from (it always said Tautulli).
- **Stats** on smaller screens: *Hot takes* shows the title, with the title of your review under it, and *About you* has room for the whole text. Large screens stay as they were.
- **Title pages**: a reviewed title that is no longer in the library says so.
- The numbers beside the filters are easier to read in the light themes.
- **My reviews**: every card has the same height, also with a very long title.
- **My reviews** shows which titles have quick notes (✎ with the number): press it to open them. *Not posted* and the new *With notes* are under *Filters*.
- **My reviews**: many *Posted on* marks no longer make a card taller; the ones that do not fit become *+3*, with their names when you point at it.
- **Stats**: on the phone the years and the person are in one row. *Plays of* shows only the name, and the linked accounts when you point at it.
- **Support**: a new look, with buttons easy to see in every theme.
- **Discover**: the two labels under the title are readable in the light themes.
- **Review reminders** wait until a season is really over: a show or an anime you follow week by week is no longer taken for finished. Reminders sent too early go away.
- **Silo watchlist**: titles that are not in the library can be added again. Link Silo again once, in *Settings › My servers*.
- **Home**, *Recently reviewed*: the rating of the first review is on the right, like the others.
- **Title pages**: *More like this* stays under the cast, with no empty space in between.
- **Title pages**: a background picture that could not be loaded no longer leaves a broken icon, and is tried again by itself.
- **Settings**: on a tall screen the list of sections starts from the first one, not from the last.
- **Your year in review**: closing it no longer leaves small changes on other pages, such as the names of the themes out of place.
- The bar at the top shows a scan as soon as it starts, also from *Settings › System*.
- **Library care**: a title you added by hand shows its cover also when it is not in the library yet, and a title without a file says *not downloaded yet* instead of *arrived*.

## 0.9.8 · 2026-12-30 · Security

### Before you update
- A security release, after a full review of the app. Updating is recommended for everybody.
- **Make a backup first.** Stored keys are locked in a new way: to go back to 0.9.7 you would need that backup, or to type the keys of your services again.
- You may have to sign in again once.

### Security
- Stronger protection for accounts, stored keys, backups and shared reviews.
- One user, or a slow server, can no longer slow Reviewarr down for everybody.
- **Library care** is more careful: when watch data is missing or old, nothing is deleted.

### What changes for you
- **Passwords**: the ones too easy to guess are refused. With two-factor sign-in, changing the password asks for a code too.
- **New users**: a password you give them is only a first one, they choose their own when they sign in.
- **Plex, Jellyfin, Emby and Silo**: if another server answers at your address, Reviewarr asks an admin or waits until users link again.
- **A link that stopped working**: admins get a notice after two days.
- **Notifications**: everybody keeps Discord, Telegram, ntfy.sh and email. Only a notification server inside your home network is reserved for admins.
- ***Most watched on the servers*** shows only when enough people watched something in the week.

### Better
- **Full backup** now holds everything: also the viewing history, corrections by hand, photos, ratings files and your own artwork. It can be up to 150 MB.
- **Restoring** shows what will change, and can be undone with the settings too.

### Fixed
- Pages open faster while the viewing history is read, and My reviews and Home no longer wait for other sites.
- Imports no longer mix up titles in Cyrillic, Japanese, Greek, Arabic and other alphabets.
- Two people watching the same title at the same time both count.
- Notifications left behind by a slow channel are sent later.
- *Fix match*, *Back to the server's details* gives back only the reviews it had moved.
- Text typed in a review or in the sign-in box is no longer lost.

## 0.9.7 · 2026-12-26 · Shared reviews, comments, people from the servers

### New
- **Share your reviews** with the other people of your Reviewarr, one by one or many at once. Everything stays private until you choose; your ratings have a switch of their own. Reviews with spoilers stay covered until you open them.
- **Comments** under a shared review, with replies as a tree you can fold, spoilers covered, and a notice that opens on the comment.
- **Import people from the servers** (*Settings › Users*): everybody on Plex, Jellyfin, Emby and Silo in one list. Choose who gets an account, confirm, and send each one their link.
- **Refresh ratings and info**, under *⋯* on the page of a title, without waiting for the next update.

### Better
- **Ratings of new titles** are read every 6 hours in their first two weeks.
- **Home**: *Continue writing* is a row of notes with the cover and your first words.
- **Saving a review**: what is missing turns red and says why, and the bar with *Save review* is lighter.
- **Importing a file**: ratings become whole numbers from 1 to 10, as everywhere in the app.

### Fixed
- **Emby**, now tried on a real server (4.10): years, play dates and episode counts are right. Run a scan after the update.
- **Jellyfin**: two Reviewarrs on the same server no longer end each other's link. If yours had stopped, link it again once.
- **Jellyfin and Emby**: an episode you mark as watched stays watched, also in a season marked unwatched.
- **Shows never started** no longer look as if you had seen some of them, when they have special episodes.
- **Spotlight** no longer waits for a source that does not answer.
- **Anime seasons** change on the same day in *Discover* and *Spotlight*.
- **Deleting a user** also deletes the plays imported for them from Tracearr or Tautulli.

## 0.9.6 · 2026-12-24 · Invites by link, a clearer Library, drafts that stay

### Better
- **Library** on the computer: one tidy row, with *★ Ratings* one click away; views are icons, the cover size is under *Add a title*, and genre and custom filters are in *Filters*.
- **My reviews** on the computer: the controls fit one row, and groups you have nothing in stay out of the way.
- **Title page**: one *Edit*, beside *Review*. It opens the review in front, also when a title has several.
- **Less memory**: about half on a real server with 32,000 titles. What a scan needed goes back to the system when it ends.
- **Settings › System** opens lighter: the unused pictures are counted again only when something changed.
- **Stats**: in *Your watching habits*, the parts of the day are centred under their percentage.
- **On a tablet**: the box of the year in review has its own row, the viewing history is a compact list, and nothing scrolls sideways in *Settings*.
- **Home** and **Calendar** no longer wait again and again when TMDB does not answer: they show the dates they already know.
- **Soon in theaters** without TMDB: a light version, with the movies of your Radarr that open in cinemas.
- **Library synced**: the dot turns yellow when the last scan is old, and grey when scans seem to have stopped.
- **Signed images**: anyone can check that an image really comes from this repository (see *Update* in the README).
- **Easier to read**: lighter greys in the dark themes, darker links and ratings in the light ones, and fewer different text sizes across the app.
- **Side menu**: on a laptop the rows are closer, so everything fits and your account stays in sight at the bottom.
- **Writing a review** on the computer: rating, title and text come first, the AI assistant is a row that opens gently, and *Save review* is always in sight. In a window that is not tall the banner gets smaller while you write, with all its buttons.
- **A rating alone is not a review**: the title stays in *To review*, in the new group *Rated*, and no longer fills *My reviews* and Home with empty entries. The rating still counts in your averages. Titles you had only rated come back to *To review*.
- **Posters**: your rating and the progress of a show can be shown on them, with two new switches in *Settings › Profile & look* (off at first); the preview beside them follows.
- **A rating you pick and do not save** is no longer lost when you leave the page: it stays in the draft, and the title is in *To review*, *Rated*.
- **Sign-in**: the page no longer flashes empty before the sign-in box.
- **Your year in review** opens on 24 December, Christmas Eve, instead of the 25th. A small *✕* takes it off Home once you have seen it. It tells one year; the ones before are under *Year in review* in the *Diary*.
- **Next**: open a title from *To review* or *My reviews* and go on to the one after it, in the order and with the filters of that page, without going back each time.
- **To review** on the computer has the layout of the Library, with the cover size slider.
- **Title page**: *Report a problem* is under *⋯*, and the line about the servers is now what *Mark watched* says when you point at it.
- **The NEW badge is gone** from posters and pages: what arrived is on Home, in *New since the last scan*.
- **Timeline** and collections on a laptop: the cards have room for their text, with the two side panels together on the right; the timeline of a show lights up *Shows* in the menu.
- **Search** (Ctrl K) opens on the last titles you opened.
- **Icons**: search, scan, notes, filters, views and collections are drawn like the ones of the menu.
- **To review**: the number in the menu follows at once when you save or delete a review, or mark a title watched.
- **A shared computer**: when somebody else signs in, the page starts afresh, so nothing of the person before stays in it.
- **Review it again**: a second review, and the changes to an earlier one, are kept as drafts while you write. Before, leaving the page lost them.
- **Titles added by hand** count in collections and on the pages of people, and *Time to review* reminds you of them once you marked them watched.
- **Empty pages** say what is missing and take you there: link your account, connect a service, start the first scan.
- **Library as a list**: each row has the start of the plot, when you watched it, and two ratings kept apart: the one you chose under *★ Ratings*, and yours.
- **On a phone**: collections and franchises show only their name, which no longer runs over the one beside it; posters and collections start in two columns, until you move the slider; the list keeps to the title and the rating you chose; the bell at the top is centred.
- **Invite someone** (*Settings › Users*): write a name and send the link, no password to make up. Write your *Home address* and *Outside address* once, and every invite gives you a link for people at home and one for the others.
- **Banner view**: titles added by hand have their wide picture too, in *Library*, *To review* and *My reviews*.
- **Settings**: on a laptop, the names of all the sections fit one row. Messages and the guide name each section as it is called now.

## 0.9.5 · 2026-12-23 · Lighter, faster, tidier

### New
- **Headlines**: a page like a magazine, day by day, up to 7 days back.
- **Library › Select**: pick many titles and change them together (watched, tags, watchlist, follow), or export them as a CSV file.
- **Library**: *★ Ratings* shows the rating you choose beside the year; *Collections* and *Franchises* can be searched by name.
- **Diary**: it opens at once. A review written on another day than the viewing has its own card, in eighteen styles, instead of the cover shown twice.
- **Stats**: the first row is made of rings, with a second lap when you pass the year before.

### On the phone
- *Library*, *Settings*, *My reviews*, *Discover*, *Media hub* and the title page are redrawn: what matters is at the top, the rest is in a panel.
- **Writing**: the text is right under the rating, and the AI assistant opens in a panel.
- **Menus**: *Library* asks which one to open, and the menu of the three dots has every page.
- **Back** closes the open window or panel first.
- **Diary**: pinch with two fingers to enlarge a page.
- Add Reviewarr to the home screen and it opens like an app (on Android it needs an https address).

### Better
- **Faster**: smaller downloads, above all with a large library.
- **First setup**: addresses work without `http://`, and *Continue* tests what you typed.
- **Reinstalling the container**: when the master key file is missing, Reviewarr says so.
- **Library care**: how it works in three steps, with the switch of the daily run in the middle.
- **Keyboard and screen readers**: filters, tabs and ratings work without the mouse.
- Light themes are easier to read, empty pages say where to start, titles added by hand show their cast, and other small fixes.

## 0.9.4 · 2026-12-21 · An independent security review

- **Security**: an independent review of the whole project found no serious problem. Its useful suggestions are in this version.
- **Behind a reverse proxy**: invite links start with `https://` by themselves, and the nginx example no longer stops the import of reviews from a large file. It also limits how often passwords and codes can be tried, and turns away slow or outdated connections.
- **Docker**: the compose file explains the optional security settings, and the installation guide keeps the data folder private.
- **Pictures**: the caches can no longer be filled with copies of the same picture, and their size is checked more often.
- **Support** page: simpler, with the button right under the words.
- **Signing out** removes from the browser the impressions typed for the assistant.
- **Diary** and **Year in review**: opening another page while they load no longer leaves them drawn over it.
- **Title page**: *Watched* is no longer shown twice: *Watched 2 times* says it already. A title marked unwatched after being seen says *Marked unwatched*, not *Not watched yet*.
- **Sidebar**: the version fits on one line again: just the version, with *develop* on that channel; the build code is in Settings › System.

## 0.9.3 · 2026-12-19 · Your year, second edition

- **Your year in review**, second edition: the average a day and the share of movies and episodes, your **round numbers** with the title that was on, your ratings beside the ones of the other sites, the titles you liked more or less than the audience, and the shows you finished beside the ones left halfway.
- **Hours and views**: a title marked as watched on Plex days after you saw it is no longer counted as seen twice.
- **Viewing history** can be searched: type a title to see every play of it, and how much of each one counts in your hours.
- **Home**: the title of your latest review has its own lettering again, in a lighter grey.
- **Settings › System** keeps what is useful to run Reviewarr: version and updates, background activity and the picture caches. The beta measurements are off.
- **ARM64**: the image also runs on a Raspberry Pi (64-bit), ARM NAS and Apple Silicon.
- **Unraid**: the template no longer asks for a master key file. Reviewarr creates the key by itself; a file of your own stays possible.
- **Support**: a small heart beside the version opens a page for whoever would like to support the project. Nothing in the app depends on it.
- Updated libraries.

## 0.9.2 · 2026-12-19 · Your own movie poster, true hours

- **The poster of your year** is drawn for you: six characters, after when and how you watch, in eighteen places, after the genre you watch most.
- **You beside the year before**: gold, silver and bronze for your first three genres, and the hours under the titles.
- Reviewarr is now free software under the GNU AGPL-3.0, and gets ready for its public beta.
- **Discover**: the link above a title you added by hand leads back to Discover, or to any other page you opened it from; it led to Movies.
- **Hide what is on the servers** is the new name of the switch in Discover: titles added by hand stay visible until the file arrives.
- **Year in review** opens again when your history holds a title that is no longer on the servers. If one page cannot be told, only that page is skipped. A page of the Diary is called yours only when you really arranged it.
- **Hours watched** are the time really spent on a title: the pauses, and the same evening written twice, are no longer added up. Stats, the Diary, the Year in review and Server activity are corrected at the first start.
- **Home**: the title of your latest review can be read again over its picture, and its text no longer stops in the middle of a word.

## 0.9.1 · 2026-12-19 · Your year in review

- **Your year in review**: from 25 December to 7 January Home shows the story of your year, full screen, one page at a time: the title that took most of your time (guess it first), how each month began, your records, the movie your year would be, how your taste changed since the year before, the face you saw most, your words, where you and the audience disagreed, what you left halfway, your own awards in envelopes to open, and three special pages of your Diary.
- **A picture to share** at the end, with the best of your year. It is made on your device; your name and the line from your review can be left out.
- After 7 January it stays in the **Diary** (Year in review), with the years before. The story is yours only.
- **Admins** also get the whole house: the most watched movies, shows and anime, and the totals of everyone together, without names. They can open the current year before 25 December.
- A notification when your year is ready (Settings › Notifications › Your year in review).
- **A title not on the server yet** has the whole page: on a movie seen at the cinema, or one in Radarr still without its file, you can take notes, write the review, post it and **Mark watched** on the day you saw it. **＋ Add to my library** is always there, also for titles in Radarr or Sonarr, and a note, a review or Mark watched add it by themselves (only for you).
- **One row of buttons** on these pages: Not interested and the Blocklist moved into **⋯**; In Radarr, Requested and Downloading are shown under the title.
- **The day you watched it stays**: when the media server gets a title you added by hand, the day you marked stays in your Diary, Stats and Year in review. The server's own watched mark is not touched: watch it again at home and it counts twice. An open page turns into the library's one by itself when the file arrives.
- **Mark watched** on a title added by hand uses the app's calendar and your date format; a small icon beside the day changes it, and Remove from my library moved into **⋯**.
- **Ratings** of a title outside your library are asked as soon as you open its page, IMDb, Metacritic and Rotten Tomatoes included.
- **Fresher ratings**: every day for 90 days after the release (it was two weeks), every week up to a year. Titles added by hand are refreshed too, and their Details are no longer empty.
- **Your impressions** for the assistant can stay as a quick note (a switch under the box, on at first), so they are not lost once the review is saved.
- **Diary**: "Nothing yet today" goes away once the day has something, also on the pages already made.
- **Where to watch** says when a movie is in cinemas in your country, also after its first day, and no longer names its source.
- Updated component: the library that sends the notifications (Apprise 2.4).

## 0.9.0 · 2026-12-16 · The Diary, version and updates

- **Diary**: a new page in the menu. Every day gets a page that makes itself, like a hand-made collage: covers cut in different ways, piles of episodes, pieces of your reviews, curiosities about the day, stickers. Turn the pages by pulling a corner, one or two at a time, on pastel or dark paper. Each rating lies on its own cover, and the episodes of a show carry its name. A day with many things fills its page, the book grows on big screens, and **Today** takes you back to the last page. It starts from your whole viewing history.
- **Themed pages**: a day mostly of one genre (war, science fiction, horror, anime and more) takes after it, always with a different look; Christmas, Halloween and other days have their own.
- **Arrange** a page your way, with the tools beside the book: move, turn, resize and restyle every piece, add stickers, words (your own too), tapes, your own writing in 16 hands and your own small pictures. What you place stays where it is, and each page can be made again or emptied on its own.
- **A view is a title really watched again**: a film paused for hours, stopped in the credits or resumed the next day now counts once, everywhere (title pages, Stats, the Diary, Server activity, also with Silo). Before, it could show as seen twice. Your existing history is corrected at the first start; the hours stay the same.
- **Cast photos**: when the server has the photo of only some people, the others now get theirs from TMDB, as on their own page.
- **Settings › Integrations**: the window of a service is only as wide as what it holds and opens under its own tile; the help for the Silo key stands beside the fields.
- **Version and updates** in Settings › System: the version you run and its notes, whether a newer one is out and what it changes, and a notification to the admins when it is. It looks on GitHub once a day and can be turned off; nothing is installed by itself.
- **Settings**: About this page explains each section, also in Notifications; the preview of Profile & look shows posters, a rating and dates the way you chose them.
- **Help** is written a step bigger.
- **Stats**: switching between directors and actors in Your people no longer changes the rest of the page.
- Updated components: Python 3.15, the web server (gunicorn 27) and the libraries behind schedules, notifications and certificates.

## Before 0.9.0

Earlier versions were private betas, from November to December 2026. In short:

- **0.8** · Discover, requests through Radarr and Sonarr, the Media hub and Library care; Silo, Emby and Tracearr; a viewing history of its own; *More like this* from your own library; ratings from MDBList and awards from OMDb; quick notes, custom filters, titles added by hand, *Posted?*; several reviews of one title; importing reviews from IMDb, Letterboxd and Trakt; themes, light mode, big screens and a redesigned Settings; a guided first sign-in; a full security audit.
- **0.7** · Jellyfin, each user's own Plex and Jellyfin accounts, your own AI keys, the review sites; a security audit.
- **0.6** · Three rounds of security work, About you, the Calendar's day view, trailers everywhere, email notifications, the in-app guide.
- **0.1 to 0.5** · The first versions: library from Plex, reviews, the writing assistant, Stats, the Calendar, users and two-factor sign-in.
