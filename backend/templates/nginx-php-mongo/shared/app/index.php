<?php
// Starting point: add the vulnerable feature here. The flag is in /flag.txt.
// MongoDB is reachable as host "db", user "root", the password is in DB_PASSWORD, database "app".
require __DIR__ . '/vendor/autoload.php';

$client = new MongoDB\Client('mongodb://db:27017', [
    'username' => 'root',
    'password' => getenv('DB_PASSWORD'),
    'authSource' => 'admin',
]);

foreach ($client->app->notes->find() as $note) {
    echo htmlspecialchars($note['body']) . "\n";
}
