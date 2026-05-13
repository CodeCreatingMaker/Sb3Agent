set_x 106;
set_y 100;
costumes "assets/24ddcb218c1641f309ce5ec01d33dcdb.png" as "skiing", "assets/cfc188ea00d206b2b5b605b77eb82b92.png" as "fallenover";
sounds "assets/83a9787d4cb6f3b7632b4ddfebf74367.wav" as "pop";

onflag {
    punktestand = 0;
    switch_costume "skiing";
    goto 0, 100;
    goto_front;
    forever {
        if key_pressed("left arrow") {
            change_x -10;
        }
        if key_pressed("right arrow") {
            change_x 10;
        }
        if mouse_down() {
            set_x mouse_x();
        }
        if touching_color(0xff0000) {
            switch_costume "fallenover";
            stop_all;
        }
    }
}
