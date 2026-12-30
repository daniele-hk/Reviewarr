# Changelog

Versions 0.x are beta. 1.0.0 will be the first stable release.

## 0.9.8 · Not released yet · Security

### Before you update
- **A security release**, after a full review of the app. Updating is recommended for everybody.
- **Make a backup first.** Stored keys are locked in a new way: going back to 0.9.7 afterwards means typing the keys of your services again, or restoring that backup.

### Security
- **Slow or oversized requests**, from outside or from another server, can no longer keep Reviewarr busy.
- **Sessions**: a change of role, password or account counts at once, also for what is already on its way, and gives this browser a new session: a copy of the old one stops working.
- **Two-factor sign-in**: changing the password asks for a code too, and new recovery codes ask for the password too.
- **Passwords** that are too easy to guess are refused when you choose a new one.
- **Password asked again** for the addresses of the invite links, and for a new address of a media server that users have linked.
- **Invites** not used yet stop working when the admin who made them is no longer an admin; an import of people still running stops too.
- **Linking an account with a code**: an administrator's account of a server can be linked only by an admin of Reviewarr, and the admins get a notice of each new link.
- **Plex, Jellyfin and Emby**: if the server at your address turns out to be another one, the users' keys are not sent to it: on Plex until an admin confirms it, on Jellyfin and Emby until each user links again.
- **Backups**: checked more strictly. The window before a restore also names the admins whose password or two-factor sign-in would change. Old sessions and invites do not come back.
- **Full backup**: on another installation, what you had closed (sharing reviews, requests, sign out after inactivity) stays closed. The window lists the settings to set again by hand.
- **After a restore**: a review made private or deleted since then is not shared again, an AI server must be allowed again, and what was switched off or taken away since stays so. *Don't delete* in Library care is kept.
- **The window before a restore** also names the accounts that come back, the users whose sign-in would change, a name that today is another person's, and the settings that would change.
- **A restore is all or nothing**: nobody can save while it works, and one that fails leaves everything as it was. A full backup never switches the daily ones off.
- **Fewer daily backups to keep** asks for the password when older copies would be deleted.
- **Deleting a user** always gets to the end, and whoever gets the same name later starts from zero. The name also leaves the histories the others see; it stays in the log for 90 days and in the backups already made.
- **Linking another account** of the same server removes what came with the first one. When a key could not be closed on its server, Reviewarr tells you where to do it.
- **Just watched**: *New since the last scan* no longer shows the others what the server account has watched.
- **First account**: the setup code is always asked when Reviewarr is opened by a public name or address, or through a proxy.
- **Sign-in over HTTPS**: the cookie belongs to that address alone. You may have to sign in again once.
- **Silo**: a profile with a PIN is linked only from inside that profile, and a PIN added later stops the link until it is made again. When the address of Silo changes, also in the container's settings, Reviewarr asks whether it is the same server; on another one, links and history start again.
- **One person, two users**: giving the same Tautulli or Tracearr person to a second user asks for a confirmation.
- **Your home network**: *Settings › Security & log* says when the address of your home on the internet is not known, and how to write it.
- **Settings file**: a copy of the last good one is kept, and used if the file gets damaged.
- **MDBList**: users can link only public lists.
- **Review assistant**: when you remove the key *Generate here* uses, no other key takes its place until you choose. Every answer has a maximum length.
- **Requests**: a title blocked, or removed by Library care, is recognised also from its other pages (an anime and its seasons).
- **Fair shares**: many pictures, feeds, comments, notices, lists, imported files or titles from outside the library of one user no longer slow down the others.
- **Two settings saved at the same moment** are both kept.
- **Other tabs** of the same browser start again when somebody else signs in or signs out. When a session ends the page starts again, and nothing private stays on the device.
- **A temporary password** or an invite opens the account at once, also while somebody is trying to guess the old password.
- **The last admin**: an admin who was only invited, or has not replaced a temporary password yet, no longer counts as one who can sign in.
- **Review assistant**: the editor says which service *Generate here* uses, and asks before your notes go to a shared one because yours is not ready.
- **Notifications**: a message is not sent on to another address when the server answers with a redirect.
- **Photos** are always drawn again before they are sent, so where and how they were taken stays with you.
- **Restore**: the window says when a backup holds keys that cannot be read any more.
- **Behind a proxy**: the examples and the guide give the same, stricter advice. If `TRUSTED_PROXIES` holds a whole network, put the address of the proxy instead.
- **The image** is built only from checked packages, and is tried again after it is published, before *latest* moves to it. Every week the published one is checked for problems found since.
- **The log** says when a job in the background does not finish, and who changed the scans, the date of a deletion and the defaults of Radarr and Sonarr. Deletions are among the warnings. It no longer names the titles somebody marks as watched.
- **Databases** made by older versions can no longer be read by the other accounts of the server.
- **The performance report** never holds the name of a person, a list or a title.
- **`docker-egress.sh`**: a wrong address is refused before anything changes, and the filter in use stays until the new one is complete.

### Shared reviews
- **Only me** also counts for drafts, for pages left open and while sharing is switched off: none of them shares the review again.
- **Spoilers**: the words of a covered review, title and comments included, reach the others only when they uncover it. A review marked with spoilers is not uncovered by an old draft or page.
- **Notices** about a comment go away when the review is private again or deleted.
- **A new text** in the place of a shared review (an import, or words written again) starts private, without the old comments.
- **Delete and Share** leave a review alone when it changed after you opened the page. The draft of a deleted review goes with it.
- **My reviews, Select** says how many of the chosen reviews the filters are hiding.

### Deleting titles
- **Library care** never counts missing or old watch data of who asked for the title, of Tautulli or of Tracearr as "not watched", keeps a show that anybody in the viewing history is still watching, follows *Don't delete* for the whole title, and leaves alone what it cannot find in the library.
- **Library care, daily run**: switching back to *Preview*, or a rule off, also stops a run that is going on. A run waits when Tautulli was not read in the last day, as it did for Tracearr.
- **Two copies** of the same title on a server count as one: watched on either is watched.
- **Lists of an admin** no longer bring back a title that was deleted from Reviewarr.
- **Delete from a title page** removes only the title and the seasons the window showed, and says which one it is in Radarr or Sonarr. From a season or an episode, the whole series goes only when you say so.
- **Requests** for a title Radarr or Sonarr already had are closed, and Library care never touches that title.
- **I'm still watching** really gives 30 more days.
- **Many deletes** in a day ask for the password also when they are made a few at a time, or from title pages. Every delete is written in the log before it starts, and when it ends with an error.
- **A rule about a user** is turned off when that user is deleted, and the admins are told.

### Fixed
- **Fix match**: *Back to the server's details* gives back only the reviews it had moved, and the reviews of seasons and episodes follow their show.
- **Viewing history**: when two people watch the same title at about the same time, both plays count.
- A settings file or master key that cannot be read for a moment is no longer replaced by a new one.
- A title with unusual characters no longer stops the notifications.
- The sign-in box is no longer emptied while you type.
- A full backup can be restored up to 150 MB (it was 60); a larger one is refused when it is made, with what to do instead.
- An error in the anime table no longer marks titles as not found.
- The pages open also while the whole viewing history is read from Tautulli or Tracearr, and one odd play no longer stops the others.
- My reviews, the drafts and Home no longer wait for TMDB or MyAnimeList, one title after the other.
- *Sign out* says so when the server did not answer.
- **A full backup is now complete**: also the viewing history, what you corrected by hand (*Fix match*, the kind of a title), the photos, the ratings files and your own artwork. Coming back, these only add what is missing.
- **Undoing a full restore** (the copy marked *before restore*) brings back the settings too, server addresses included, not only the database.
- **A link that stopped working**: admins get a notice when a user's link to a media server has not been read for two days. Until it works again, or is removed, *Nobody watched it* leaves the titles of that server alone.
- ***Most watched on the servers*** in Spotlight shows only when at least three people watched something in the week, and only titles that two or more of them finished.
- **Notification channels on your home network** are for admins only, also the ones made before this version. The user gets a notice under the bell.
- **A password you give to a new user** is only a first one: they choose their own when they sign in. An invite link still needs none.
- A develop build that is very far behind is no longer shown as *Up to date*.
- *Edit words* in the Diary shows its pencil again.
- **Imports**: titles in Cyrillic, Japanese, Greek, Arabic and other alphabets are no longer mixed up with each other.
- A save that ends after you opened another title no longer writes on that one; if it fails, your words are kept as a draft.
- Notifications left behind by a slow channel are sent later, for up to a day.
- A request approved twice, because Radarr or Sonarr answered too late, is no longer closed as *Already there*.
- An animated GIF chosen as the icon of a Discord channel becomes a still picture.
- You can delete your comment, or make your reviews private, also while sharing is switched off.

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
