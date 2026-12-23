# Changelog

Versions 0.x are beta. 1.0.0 will be the first stable release.

## 0.9.5 · Not released yet

- **Reinstalling the container**: when the master key file is not connected again, Reviewarr now says so, at sign-in, in Settings › Security and in the container's log. Before, the codes of the authenticator app were only called wrong.
- **Headlines**: a new page, like a magazine, day by day: a large story, rows of pictures, wide bands and short lists, with the large story changing side as you go down. Older headlines are added while you scroll, up to 7 days back.
- **Library**: *★ Ratings* shows the audience rating beside the year, whatever the sort, and lets you choose which one (IMDb, Metascore, Rotten Tomatoes, Letterboxd…).
- **Library › Select**: pick many titles and change them together: watched or unwatched, tags, watchlist, follow, NEW marks, or export the list as a CSV file. Admins can also keep them from Library care and move them between Anime and Movies / Shows. *Mark all as seen* is now in there.
- **Diary**: a review written on another day than the viewing no longer shows the cover again, as if you had watched it twice. It is a card with the title, the day you saw it, your rating and your words, in eighteen styles (a clapperboard, a school report, a film strip, a postcard…). Pages you arranged stay as they are. Curiosities can also come as a cinema ticket.
- **Diary**: it opens at once. The latest pages are prepared in the background while you use the rest of the app, and a page no longer waits for other sites about reviews of titles outside your library, which could take minutes.
- **Diary › Arrange**: smaller buttons to add a picture or put your words on the page.
- **Library care**: Overview shows how it works in three steps, with the switch of the daily run (*Preview* / *On*) in the middle, and a rule that is on says when it is waiting for it. The columns are aligned again.
- **Library on the phone**: the covers start at the top. Search, *Filters* and the status stay in view; genre, custom filters, sort, view, ratings, cover size and Select are in the panel that *Filters* opens. *Collections* and *Franchises* work the same way, with two piles a row.
- **More room on the phone**: *Settings* has one button that opens all its sections, *My reviews* keeps the search and four groups in view, *Discover* has its options under ☰, and on a title page the name is beside the poster, so your review starts higher. *Settings › Users* fits the screen, and *Media hub* has its menu on one button.
- **Menus on the phone**: *Library* asks which one to open (Movies, Shows or Anime), and the menu of the three dots is in two columns, all in view: the first lines, *Shows* included, were cut off the top. Long labels fit the library's status buttons, and every kind of channel in *Settings › Notifications* can be reached. The notifications under the bell are no longer cut on the left.
- **The phone's Back button** closes the open window, panel or menu first, and the page stays where it was. Small buttons and switches are easier to press.
- **Closer to the Diary**: pinch with two fingers to enlarge a page, move it with one, tap twice to see it whole again.
- **Viewing history on the phone**: one compact line per play, grouped by day; tap it for the quality, the progress and the title. The caches in *Settings › System* have *Clear* in view too.
- **Writing on the phone**: the text is right under the rating, *Save review* is always in view and the AI assistant opens in a panel from its button beside it. The banner of the title is smaller while you write.
- **On the phone's home screen**: add Reviewarr from the browser's menu and it opens like an app, without the browser's bar (on Android it needs an https address).
- **Faster to load**: the files of the app are sent compressed, less than a third of the size, and are downloaded again only after an update.
- **Keyboard and screen readers**: filters, switches, tabs, colours, service tiles and the 1 to 10 of a rating are reached with *Tab* and pressed with *Enter* or *Space*, and every field says its name.
- **Year in review**: after closing it, Back no longer opens it again.
- **First setup**: an address typed without `http://` is accepted, *Continue* tests what you typed instead of losing it, *Enter* goes on, and Home asks for a server only once, whichever it is.
- **Copy** says so when the browser did not copy, for example the master key.
- **Large libraries**: the list of *Movies*, *Shows* and *Anime* is less than half the size, and is not downloaded again when nothing changed.
- **Empty pages** have a button that takes you where to start.
- **Collections and Franchises**: a search by name, on the computer too. Before, a word typed in the search of *Posters* kept hiding collections without being shown.
- **Light themes**: buttons and fields have an edge you can see, the genres on a title page are readable. In every theme the buttons that delete are red.
- **Settings › Integrations**: the Plex token field says where to find the token, and the hints of the other services are short enough to be read whole.
- **Titles added by hand**: their page shows the cast.
- **Home**: the boxes of *This month* are centred, with more space between them.
- **Support**: GitHub Sponsors beside Ko-fi, every month or once.
- **Stats**: the first row is now made of rings, episodes too. When you pass the year before, a second lap starts over the first in a colour that goes with your accent.
- **Unraid**: Community Apps asks whether to install *latest* or *develop*.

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
