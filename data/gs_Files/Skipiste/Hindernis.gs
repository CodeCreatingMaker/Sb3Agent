hide;
set_x -70;
set_y -32.04599999999999;
set_size 60;
costumes "assets/c6f535426609f04072233078dea535bd.svg" as "Felsen", "assets/b2dd117bfa88813398d7a8ced90f6273.svg" as "Baum";
sounds "assets/83a9787d4cb6f3b7632b4ddfebf74367.wav" as "pop";
var hindernis_x = -70;

onflag {
    hide;
    go_backward 1;
    forever {
        hindernis_x = random(-200, 200);
        goto hindernis_x, -180;
        if random(1, 2) == 1 {
            switch_costume "Felsen";
        } else {
            switch_costume "Baum";
        }
        show;
        glide 2, hindernis_x, 180;
        hide;
        punktestand = punktestand + 1;
    }
}
